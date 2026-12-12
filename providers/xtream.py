# -*- coding: utf-8 -*-
"""
مزوّد **Xtream Codes** (providers.xtream).

يقرأ خادم Xtream عبر `player_api.php`:
- مصادقة + معلومات الخادم/الحساب (`server_info`/`user_info`).
- **المباشر**: `get_live_categories` + `get_live_streams` (+ `get_short_epg`).
- **VOD**: `get_vod_categories` + `get_vod_streams` + `get_vod_info`.
- **المسلسلات**: `get_series_categories` + `get_series` + `get_series_info` (مواسم/حلقات).
- بناء روابط البث: `live_url`, `vod_url`, `series_url` (+ رابط legacy).
- معالجة أخطاء + **مهلات** + retries + تنفيذ في خيوط (من `BaseProvider`).

يبني على `Source` الموحّد (المرحلة 1). متوافق Python 3.8+، بدون تبعيات.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote

try:
    from ..models import Source, SourceType
    from .base import BaseProvider
    from .errors import AuthenticationError, NotFoundError, ParseError, ProviderError
    from .http_client import DEFAULT_MAX_BYTES, request as http_request
    from .media import Category, Episode, MediaItem, MediaKind, Season, Series
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from providers.base import BaseProvider  # type: ignore
    from providers.errors import AuthenticationError, NotFoundError, ParseError, ProviderError  # type: ignore
    from providers.http_client import DEFAULT_MAX_BYTES, request as http_request  # type: ignore
    from providers.media import Category, Episode, MediaItem, MediaKind, Season, Series  # type: ignore

__all__ = ["XtreamProvider"]


def _s(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return str(value).strip() or None


def _first(d: Dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return default


_EXT_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")


def _safe_extension(value: Any, default: str = "mp4") -> str:
    """تنقية container_extension: أحرف/أرقام فقط (لا مسارات ولا نقاط).

    أي قيمة غير مطابقة كلياً (مثل ``mp4/../../x``) تسقط للافتراضي الآمن
    بدل ترقيعها، حتى لا تُبنى روابط بث بمسار مُتلاعب به.
    """
    text = _s(value)
    if text:
        text = text.lstrip(".")
        if _EXT_RE.match(text):
            return text
    return default


class XtreamProvider(BaseProvider):
    """مزوّد Xtream Codes."""

    provider_type = "xtream"

    def __init__(self, source: Source, *, timeout: float = 15.0, retries: int = 2,
                 user_agent: Optional[str] = None, verify_tls: bool = True,
                 headers: Optional[Dict[str, str]] = None,
                 live_extension: str = "ts",
                 max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        super().__init__(source, timeout=timeout, retries=retries,
                         user_agent=user_agent, verify_tls=verify_tls, headers=headers,
                         max_bytes=max_bytes)
        server = _s(source.url) or _s(source.portal)
        if not server:
            raise ProviderError("Xtream: server/url مطلوب", provider=self.provider_type)
        self.server = server.rstrip("/")
        self.username = _s(source.username)
        self.password = _s(source.password)
        if not self.username or not self.password:
            raise AuthenticationError("Xtream: username و password مطلوبان", provider=self.provider_type)
        self.live_extension = _safe_extension(live_extension, "ts")
        self.api_url = self.server + "/player_api.php"
        self._account_cache: Optional[Dict[str, Any]] = None

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _api(self, action: Optional[str] = None, **params: Any) -> Any:
        query = {"username": self.username, "password": self.password}
        if action:
            query["action"] = action
        for k, v in params.items():
            if v is not None:
                query[k] = v
        url = self.api_url + "?" + _encode_query(query)
        kwargs = self._request_kwargs()
        kwargs["headers"] = {**self.base_headers, **(kwargs.get("headers") or {})}
        resp = http_request(url, **kwargs)
        try:
            data = resp.json()
        except ParseError:
            raise
        return data

    # ------------------------------------------------------------------
    # مصادقة / معلومات
    # ------------------------------------------------------------------
    def account(self, *, refresh: bool = False) -> Dict[str, Any]:
        """معلومات الخادم + الحساب. يتحقق من المصادقة بصرامة.

        نجاح المصادقة يتطلب: ``user_info`` قاموساً، و``auth == 1``
        (يُقبل ``1`` و``"1"`` فقط)، و``status`` ليست
        disabled/expired/banned. أي شكل آخر (غياب user_info، auth مفقود
        أو 0 أو نص آخر) فشل مصادقة — لا نجاح كاذب.
        """
        if self._account_cache is not None and not refresh:
            return self._account_cache
        data = self._api()
        if not isinstance(data, dict):
            raise ParseError("Xtream: شكل استجابة غير متوقع", provider=self.provider_type)
        user = data.get("user_info")
        if not isinstance(user, dict):
            raise AuthenticationError(
                "Xtream: المصادقة فاشلة (لا توجد user_info صالحة)",
                provider=self.provider_type)
        status = str(user.get("status", "")).strip().lower()
        if status in ("disabled", "expired", "banned"):
            raise AuthenticationError(
                "Xtream: الحساب غير مصرّح (status=%s)" % status,
                provider=self.provider_type)
        auth = user.get("auth")
        auth_ok = (auth == 1 and not isinstance(auth, bool)) or \
            (isinstance(auth, str) and auth.strip() == "1")
        if not auth_ok:
            raise AuthenticationError(
                "Xtream: المصادقة فاشلة (auth غير مؤكد)",
                provider=self.provider_type)
        self._account_cache = data
        return data

    def authenticate(self) -> bool:
        """تحقق من صحة البيانات؛ يرفع `AuthenticationError` عند الفشل."""
        self.account(refresh=True)
        return True

    @property
    def server_info(self) -> Dict[str, Any]:
        info = self.account().get("server_info")
        return info if isinstance(info, dict) else {}

    @property
    def user_info(self) -> Dict[str, Any]:
        info = self.account().get("user_info")
        return info if isinstance(info, dict) else {}

    # ------------------------------------------------------------------
    # التصنيفات
    # ------------------------------------------------------------------
    def live_categories(self) -> List[Category]:
        return self._categories("get_live_categories", MediaKind.LIVE)

    def vod_categories(self) -> List[Category]:
        return self._categories("get_vod_categories", MediaKind.MOVIE)

    def series_categories(self) -> List[Category]:
        return self._categories("get_series_categories", MediaKind.SERIES)

    def _categories(self, action: str, kind: MediaKind) -> List[Category]:
        data = self._api(action)
        return _parse_categories(data, kind)

    # ------------------------------------------------------------------
    # المباشر
    # ------------------------------------------------------------------
    def live_streams(self, category_id: Optional[str] = None) -> List[MediaItem]:
        params: Dict[str, Any] = {}
        if category_id is not None:
            params["category_id"] = category_id
        data = self._api("get_live_streams", **params)
        return [self._live_from_raw(x) for x in _as_list(data)]

    def _live_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        sid = _s(_first(x, "stream_id", "id"))
        cmd_str = _s(_first(x, "direct_source", "stream_url", default=""))
        if sid:
            stream_url = cmd_str or self.live_url(sid, ext=self.live_extension)
        else:
            stream_url = cmd_str
        return MediaItem(
            id=sid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.LIVE,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_url=stream_url,
            stream_id=sid,
            category_id=_s(x.get("category_id")),
            category_name=_s(_first(x, "category_name", "category")),
            group=_s(_first(x, "category_name", "category")),
            logo=_s(_first(x, "stream_icon", "icon", "cover")),
            tvg_id=_s(_first(x, "epg_channel_id", "tvg_id")),
            number=_to_int(_first(x, "num", "number")),
            extra={k: v for k, v in x.items()},
        )

    def short_epg(self, stream_id: str, limit: int = 4) -> List[Dict[str, Any]]:
        data = self._api("get_short_epg", stream_id=stream_id, limit=limit)
        if isinstance(data, dict):
            return _as_list(data.get("epg_listings") or data.get("epg") or data.get("data"))
        return _as_list(data)

    # ------------------------------------------------------------------
    # VOD
    # ------------------------------------------------------------------
    def vod_streams(self, category_id: Optional[str] = None) -> List[MediaItem]:
        params: Dict[str, Any] = {}
        if category_id is not None:
            params["category_id"] = category_id
        data = self._api("get_vod_streams", **params)
        return [self._vod_from_raw(x) for x in _as_list(data)]

    def _vod_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        sid = _s(_first(x, "stream_id", "id"))
        ext = _safe_extension(_first(x, "container_extension", "extension"))
        return MediaItem(
            id=sid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.MOVIE,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_url=self.vod_url(sid, ext=ext) if sid else _s(x.get("direct_source")),
            stream_id=sid,
            category_id=_s(x.get("category_id")),
            category_name=_s(_first(x, "category_name", "category")),
            logo=_s(_first(x, "stream_icon", "cover", "movie_image", "icon")),
            container_extension=ext,
            rating=_first(x, "rating", "rating_5based"),
            added=_s(_first(x, "added", "releasedate", "release_date")),
            year=_s(_first(x, "year", "releasedate")),
            extra={k: v for k, v in x.items()},
        )

    def vod_info(self, vod_id: str) -> MediaItem:
        data = self._api("get_vod_info", vod_id=vod_id)
        if not isinstance(data, dict):
            raise NotFoundError("Xtream: VOD غير موجود %s" % vod_id, provider=self.provider_type)
        info = data.get("info")
        if info is None:
            info = {}
        if not isinstance(info, dict):
            raise ParseError("Xtream: info في get_vod_info ليست قاموساً",
                             provider=self.provider_type)
        movie = data.get("movie_data")
        if movie is None:
            movie = {}
        if not isinstance(movie, dict):
            raise ParseError("Xtream: movie_data في get_vod_info ليست قاموساً",
                             provider=self.provider_type)
        sid = _s(_first(movie, "stream_id", "id", default=vod_id))
        ext = _safe_extension(_first(movie, "container_extension", "extension",
                                     default=_first(info, "container_extension")))
        return MediaItem(
            id=sid or vod_id,
            name=_s(_first(info, "name", "title", default=_first(movie, "name"))) or "",
            kind=MediaKind.MOVIE,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_url=self.vod_url(sid, ext=ext),
            stream_id=sid,
            category_id=_s(_first(movie, "category_id", "category")),
            logo=_s(_first(info, "movie_image", "cover", "cover_big")),
            container_extension=ext,
            description=_s(_first(info, "plot", "description", "overview")),
            genre=_s(info.get("genre")),
            year=_s(_first(info, "releasedate", "year")),
            rating=_first(info, "rating", "rating_5based"),
            duration=_to_float(_first(info, "duration_secs", "duration")),
            extra={"info": info, "movie_data": movie},
        )

    # ------------------------------------------------------------------
    # المسلسلات
    # ------------------------------------------------------------------
    def series(self, category_id: Optional[str] = None) -> List[MediaItem]:
        params: Dict[str, Any] = {}
        if category_id is not None:
            params["category_id"] = category_id
        data = self._api("get_series", **params)
        return [self._series_from_raw(x) for x in _as_list(data)]

    def _series_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        sid = _s(_first(x, "series_id", "id"))
        return MediaItem(
            id=sid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.SERIES,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_id=sid,
            category_id=_s(x.get("category_id")),
            category_name=_s(_first(x, "category_name", "category")),
            logo=_s(_first(x, "cover", "cover_big", "stream_icon")),
            description=_s(_first(x, "plot", "description")),
            genre=_s(x.get("genre")),
            year=_s(_first(x, "year", "releaseDate", "release_date")),
            rating=_first(x, "rating", "rating_5based"),
            extra={k: v for k, v in x.items()},
        )

    def series_info(self, series_id: str) -> Series:
        data = self._api("get_series_info", series_id=series_id)
        if not isinstance(data, dict):
            raise NotFoundError("Xtream: Series غير موجود %s" % series_id, provider=self.provider_type)
        info = data.get("info")
        if info is None:
            info = {}
        if not isinstance(info, dict):
            raise ParseError("Xtream: info في get_series_info ليست قاموساً",
                             provider=self.provider_type)
        episodes_raw = data.get("episodes") or {}
        seasons: List[Season] = []
        for season_key, eps in _iter_episodes(episodes_raw):
            ep_list: List[Episode] = []
            for e in _as_list(eps):
                eid = _s(_first(e, "id", "episode_id", default=""))
                season_num = _to_int(_first(e, "season", default=season_key))
                ext = _safe_extension(_first(e, "container_extension", "extension"))
                ep_info = e.get("info") if isinstance(e.get("info"), dict) else {}
                stream_id = _s(_first(e, "id", "stream_id", default=eid))
                ep_list.append(Episode(
                    id=eid or stream_id or "",
                    title=_s(_first(e, "title", "name")) or "",
                    season=season_num,
                    episode=_to_int(_first(e, "episode_num", "episode", "number")),
                    stream_id=stream_id,
                    container_extension=ext,
                    stream_url=self.series_url(stream_id, ext=ext) if stream_id else None,
                    duration=_to_float(_first(e, "duration", "duration_secs",
                                              default=_first(ep_info, "duration"))),
                    description=_s(_first(e, "plot", "description", default=_first(ep_info, "plot"))),
                    logo=_s(_first(e, "movie_image", "cover", default=_first(ep_info, "movie_image"))),
                    air_date=_s(_first(e, "air_date", "releasedate", default=_first(ep_info, "releasedate"))),
                    extra=e,
                ))
            ep_list.sort(key=lambda e: (e.season or 0, e.episode or 0))
            seasons.append(Season(number=_to_int(season_key) or 0, name="Season %s" % season_key, episodes=ep_list))
        seasons.sort(key=lambda s: s.number)
        return Series(
            id=_s(series_id) or "",
            name=_s(_first(info, "name", "title")) or "",
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            category_id=_s(info.get("category_id")),
            category_name=_s(_first(info, "category_name", "category")),
            cover=_s(_first(info, "cover", "cover_big", "movie_image")),
            description=_s(_first(info, "plot", "description", "overview")),
            genre=_s(info.get("genre")),
            year=_s(_first(info, "year", "releaseDate", "release_date")),
            rating=_first(info, "rating", "rating_5based"),
            seasons=seasons,
            extra={k: v for k, v in data.items() if k != "episodes"},
        )

    # ------------------------------------------------------------------
    # بناء روابط البث
    # ------------------------------------------------------------------
    def _auth_path(self) -> str:
        return "%s/%s" % (quote(self.username or "", safe=""), quote(self.password or "", safe=""))

    def live_url(self, stream_id: str, ext: Optional[str] = None) -> str:
        ext = _safe_extension(ext or self.live_extension, "ts")
        return "%s/live/%s/%s.%s" % (self.server, self._auth_path(), quote(str(stream_id), safe=""), ext)

    def vod_url(self, stream_id: str, ext: Optional[str] = None) -> str:
        ext = _safe_extension(ext)
        return "%s/movie/%s/%s.%s" % (self.server, self._auth_path(), quote(str(stream_id), safe=""), ext)

    def series_url(self, stream_id: str, ext: Optional[str] = None) -> str:
        ext = _safe_extension(ext)
        return "%s/series/%s/%s.%s" % (self.server, self._auth_path(), quote(str(stream_id), safe=""), ext)

    def live_url_legacy(self, stream_id: str, ext: Optional[str] = None) -> str:
        """صيغة قديمة `{server}/{user}/{pass}/{id}` (+ امتداد اختياري)."""
        base = "%s/%s/%s" % (self.server, self._auth_path(), quote(str(stream_id), safe=""))
        return base + ("." + _safe_extension(ext, "ts") if ext else "")


# ---------------------------------------------------------------------------
# أدوات
# ---------------------------------------------------------------------------

def _encode_query(query: Dict[str, Any]) -> str:
    from urllib.parse import urlencode
    return urlencode({k: v for k, v in query.items() if v is not None})


def _as_list(data: Any) -> List[Dict[str, Any]]:
    """قائمة عناصر من استجابة Xtream.

    قاموس خطأ (``error``/``message`` بلا معرّف، أو ``user_info`` بمصادقة
    فاشلة) يعيد قائمة فارغة — لا يُبنى منه عنصر وهمي واحد. قاموس مفرد
    يُقبل فقط إن حمل مفاتيح عنصر حقيقي (معرّف/اسم/تصنيف).
    """
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        inner = data.get("data") or data.get("results") or data.get("items")
        if isinstance(inner, list):
            return [x for x in inner if isinstance(x, dict)]
        if data.get("error"):
            return []
        user = data.get("user_info")
        if isinstance(user, dict) and user.get("auth") not in (1, "1"):
            return []
        item_keys = ("category_id", "category_name", "stream_id", "series_id",
                     "id", "name", "title")
        if any(data.get(k) not in (None, "") for k in item_keys):
            return [data]
        return []
    return []


def _parse_categories(data: Any, kind: MediaKind) -> List[Category]:
    out: List[Category] = []
    for x in _as_list(data):
        cid = _s(_first(x, "category_id", "id", default=""))
        name = _s(_first(x, "category_name", "name", default="")) or ""
        out.append(Category(id=cid or name, name=name, kind=kind,
                            extra={k: v for k, v in x.items()}))
    return out


def _iter_episodes(episodes_raw: Any):
    """يُعيد (season_key, [episodes]) من أشكال Xtream المتعددة."""
    if isinstance(episodes_raw, dict):
        for key, value in episodes_raw.items():
            yield key, value
    elif isinstance(episodes_raw, list):
        # قائمة مسطحة
        grouped: Dict[Any, List[Any]] = {}
        for e in episodes_raw:
            if not isinstance(e, dict):
                continue
            season = _first(e, "season", "season_number", default=1)
            grouped.setdefault(season, []).append(e)
        for key, value in grouped.items():
            yield key, value


def _to_int(value: Any) -> Optional[int]:
    try:
        if value in (None, ""):
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> Optional[float]:
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
