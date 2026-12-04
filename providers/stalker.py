# -*- coding: utf-8 -*-
"""
مزوّد **Stalker / Ministra** (providers.stalker).

بوابات Stalker عبر `server/load.php` (أو `portal.php`):
- **MAC + Token + Profile**: `mac` (Cookie) + `token` (Bearer) + `profile` + handshake لتجديد الـ token.
- **المباشر**: `get_genres` + `get_ordered_list`/`get_all_channels` + `create_link`.
- **VOD**: `get_categories` + `get_ordered_list` + `create_link`.
- **المسلسلات**: `get_categories` + `get_ordered_list` + مواسم/حلقات.
- معالجة أخطاء + **مهلات** + retries + **إعادة مصادقة** مرة عند 401/403 + خيوط (من `BaseProvider`).

يبني على `Source` الموحّد (المرحلة 1). متوافق Python 3.8+، بدون تبعيات.
طبقة API الخاصة بـ Stalker متفاوتة بين البوابات؛ التحليل متسامح ويحافظ على البيانات الخام في `extra`.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

try:
    from ..models import Source, SourceType, normalize_mac
    from .base import BaseProvider
    from .errors import (AuthenticationError, NetworkError, NotFoundError,
                         ParseError, ProviderError, ProviderTimeoutError)
    from .http_client import request as http_request
    from .media import Category, Episode, MediaItem, MediaKind, Season, Series
except ImportError:  # pragma: no cover
    from models import Source, SourceType, normalize_mac  # type: ignore
    from providers.base import BaseProvider  # type: ignore
    from providers.errors import (AuthenticationError, NetworkError, NotFoundError,  # type: ignore
                                  ParseError, ProviderError, ProviderTimeoutError)
    from providers.http_client import request as http_request  # type: ignore
    from providers.media import Category, Episode, MediaItem, MediaKind, Season, Series  # type: ignore

__all__ = ["StalkerProvider"]

_URL_RE = re.compile(r"(?:https?|rtsp|rtmp|rtmps|rtsps|mms|mmsh|udp|rtp)://[^\s'\"<>]+", re.IGNORECASE)
_MAG_UA = "Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
_DEFAULT_MAC = "00:1A:79:00:00:00"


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


class StalkerProvider(BaseProvider):
    """مزوّد Stalker / Ministra."""

    provider_type = "stalker"

    def __init__(self, source: Source, *, timeout: float = 15.0, retries: int = 2,
                 user_agent: Optional[str] = None, verify_tls: bool = True,
                 headers: Optional[Dict[str, str]] = None,
                 mac: Optional[str] = None, token: Optional[str] = None,
                 profile: Optional[str] = None, timezone: Optional[str] = None,
                 language: Optional[str] = None, auto_reauth: bool = True) -> None:
        super().__init__(source, timeout=timeout, retries=retries,
                         user_agent=user_agent or _MAG_UA, verify_tls=verify_tls, headers=headers)
        portal = _s(source.url) or _s(source.portal)
        if not portal:
            raise ProviderError("Stalker: portal/url مطلوب", provider=self.provider_type)
        self.portal = portal
        self.mac = normalize_mac(mac or source.mac) or _DEFAULT_MAC
        self.token: Optional[str] = _s(token) or _s(source.token)
        self.profile: Optional[str] = _s(profile) or _s(source.profile)
        self.timezone = _s(timezone) or _s(source.timezone) or "Europe/London"
        self.language = _s(language) or _s(source.language) or "en"
        self.auto_reauth = auto_reauth
        self.profile_info: Dict[str, Any] = {}   # نتيجة get_profile
        self.load_url = self._resolve_load_url(portal)

    # ------------------------------------------------------------------
    # تهيئة الـ endpoint + headers
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_load_url(portal: str) -> str:
        base = portal.strip().rstrip("/")
        low = base.lower()
        if low.endswith("server/load.php") or low.endswith("load.php") or low.endswith("portal.php"):
            return base
        # أزل اللاحقة الشائعة /c أو /stalker_portal/c
        if low.endswith("/c"):
            base = base[:-2].rstrip("/")
        return base + "/server/load.php"

    @property
    def portal_root(self) -> str:
        base = self.portal.strip().rstrip("/")
        if base.lower().endswith("/c"):
            base = base[:-2].rstrip("/")
        return base

    def _headers(self) -> Dict[str, str]:
        cookie = "mac=%s; stb_lang=%s; timezone=%s;" % (self.mac, self.language, self.timezone)
        hdrs = {
            "User-Agent": self.user_agent,
            "X-User-Agent": "Model: MAG250; Link: WiFi",
            "Cookie": cookie,
            "Referer": self.portal_root + "/",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
        }
        if self.token:
            hdrs["Authorization"] = "Bearer %s" % self.token
        hdrs.update(self.base_headers)
        return hdrs

    # ------------------------------------------------------------------
    # طبقة API
    # ------------------------------------------------------------------
    def _api(self, type_: str, action: str, params: Optional[Dict[str, Any]] = None,
             *, _reauth_done: bool = False) -> Any:
        query = {"type": type_, "action": action, "JsHttpRequest": "1-xml"}
        if params:
            query.update({k: v for k, v in params.items() if v is not None})
        url = self.load_url + "?" + urlencode(query)
        kwargs = self._request_kwargs()
        kwargs["headers"] = self._headers()
        try:
            resp = http_request(url, **kwargs)
            data = resp.json()
        except AuthenticationError:
            if self.auto_reauth and not _reauth_done:
                self.handshake()
                return self._api(type_, action, params, _reauth_done=True)
            raise
        except ProviderError:
            raise
        # Stalker قد يُرجع خطأ داخل js
        if isinstance(data, dict):
            js = data.get("js", data)
            if isinstance(js, dict) and js.get("error") and not _reauth_done and self.auto_reauth:
                # محاولة إعادة مصادقة مرة
                self.handshake()
                return self._api(type_, action, params, _reauth_done=True)
        return data

    @staticmethod
    def _js(data: Any) -> Any:
        if isinstance(data, dict) and "js" in data:
            return data["js"]
        return data

    @staticmethod
    def _data_list(js: Any) -> List[Dict[str, Any]]:
        if isinstance(js, list):
            return [x for x in js if isinstance(x, dict)]
        if isinstance(js, dict):
            inner = js.get("data") or js.get("results") or js.get("items") or js.get("list")
            if isinstance(inner, list):
                return [x for x in inner if isinstance(x, dict)]
            if isinstance(inner, dict):
                return [v for v in inner.values() if isinstance(v, dict)]
        return []

    # ------------------------------------------------------------------
    # المصادقة (MAC + Token + Profile)
    # ------------------------------------------------------------------
    def handshake(self) -> Dict[str, Any]:
        """`type=stb&action=handshake` → يجلب/يجدّد `token`."""
        data = self._api("stb", "handshake", {"token": self.token or ""}, _reauth_done=True)
        js = self._js(data)
        token = None
        if isinstance(js, dict):
            token = _s(js.get("token")) or _s(js.get("Token"))
        if token:
            self.token = token
        return js if isinstance(js, dict) else {}

    # alias
    def get_token(self) -> Optional[str]:
        self.handshake()
        return self.token

    def authenticate(self) -> bool:
        """handshake + تحقق؛ يرفع عند الفشل."""
        self.handshake()
        return True

    def get_profile(self) -> Dict[str, Any]:
        """`type=stb&action=get_profile` → معلومات المستخدم/البوابة."""
        data = self._api("stb", "get_profile", {"mac": self.mac, "profile": self.profile})
        js = self._js(data)
        self.profile_info = js if isinstance(js, dict) else {}
        return self.profile_info

    # ------------------------------------------------------------------
    # المباشر (Live TV)
    # ------------------------------------------------------------------
    def live_categories(self) -> List[Category]:
        data = self._api("itv", "get_genres")
        return _stalker_categories(self._js(data), MediaKind.LIVE)

    # alias
    def genres(self) -> List[Category]:
        return self.live_categories()

    def live_streams(self, category_id: Optional[str] = None, page: int = 1) -> List[MediaItem]:
        params = {"genre": category_id if category_id not in (None, "") else "*", "p": page, "JsHttpRequest": "1-xml"}
        data = self._api("itv", "get_ordered_list", params)
        return [self._live_from_raw(x) for x in self._data_list(self._js(data))]

    def all_channels(self) -> List[MediaItem]:
        """`get_all_channels` — كل القنوات."""
        data = self._api("itv", "get_all_channels")
        return [self._live_from_raw(x) for x in self._data_list(self._js(data))]

    def _live_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        cid = _s(_first(x, "id", "ch_id", "number"))
        return MediaItem(
            id=cid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.LIVE,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_id=cid,
            cmd=_s(_first(x, "cmd", "mc_cmd")),
            category_id=_s(_first(x, "tv_genre_id", "genre_id", "category_id")),
            logo=_stalker_logo(_first(x, "logo", "stream_icon", "icon")),
            tvg_id=_s(_first(x, "xmltv_id", "epg_id", "tvg_id")),
            number=_to_int(_first(x, "number", "ch_num", "num")),
            extra={k: v for k, v in x.items()},
        )

    # ------------------------------------------------------------------
    # VOD
    # ------------------------------------------------------------------
    def vod_categories(self) -> List[Category]:
        data = self._api("vod", "get_categories")
        return _stalker_categories(self._js(data), MediaKind.MOVIE)

    def vod_streams(self, category_id: Optional[str] = None, page: int = 1) -> List[MediaItem]:
        params = {"category": category_id if category_id not in (None, "") else "*", "p": page, "JsHttpRequest": "1-xml"}
        data = self._api("vod", "get_ordered_list", params)
        return [self._vod_from_raw(x) for x in self._data_list(self._js(data))]

    def _vod_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        mid = _s(_first(x, "id", "movie_id", "video_id"))
        return MediaItem(
            id=mid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.MOVIE,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_id=mid,
            cmd=_s(_first(x, "cmd", "mc_cmd")),
            category_id=_s(x.get("category_id")),
            category_name=_s(x.get("category_name")),
            logo=_stalker_logo(_first(x, "screenshot_uri", "cover", "logo", "icon")),
            description=_s(_first(x, "description", "plot")),
            genre=_s(_first(x, "genre", "category_name")),
            year=_s(_first(x, "year", "released")),
            rating=_to_float(_first(x, "rating_imdb", "rating")),
            duration=_parse_duration(_first(x, "time", "duration", "len")),
            extra={k: v for k, v in x.items()},
        )

    # ------------------------------------------------------------------
    # المسلسلات (Series)
    # ------------------------------------------------------------------
    def series_categories(self) -> List[Category]:
        data = self._api("series", "get_categories")
        return _stalker_categories(self._js(data), MediaKind.SERIES)

    def series(self, category_id: Optional[str] = None, page: int = 1) -> List[MediaItem]:
        params = {"category": category_id if category_id not in (None, "") else "*", "p": page, "JsHttpRequest": "1-xml"}
        data = self._api("series", "get_ordered_list", params)
        return [self._series_from_raw(x) for x in self._data_list(self._js(data))]

    def _series_from_raw(self, x: Dict[str, Any]) -> MediaItem:
        sid = _s(_first(x, "id", "series_id", "movie_id"))
        return MediaItem(
            id=sid or _s(x.get("name")) or "",
            name=_s(_first(x, "name", "title")) or "",
            kind=MediaKind.SERIES,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            stream_id=sid,
            cmd=_s(_first(x, "cmd", "mc_cmd")),
            category_id=_s(x.get("category_id")),
            category_name=_s(x.get("category_name")),
            logo=_stalker_logo(_first(x, "screenshot_uri", "cover", "logo", "icon")),
            description=_s(_first(x, "description", "plot")),
            genre=_s(x.get("genre")),
            year=_s(_first(x, "year", "released")),
            rating=_to_float(_first(x, "rating_imdb", "rating")),
            extra={k: v for k, v in x.items()},
        )

    def series_info(self, series_id: str) -> Series:
        """معلومات مسلسل + مواسم/حلقات (تحليل متسامح لأشكال Ministra المتعددة)."""
        data = self._api("series", "get_ordered_list", {"movie_id": series_id, "JsHttpRequest": "1-xml"})
        js = self._js(data)
        seasons = _parse_stalker_series(js, series_id, self)
        # معلومات عامة
        info = js if isinstance(js, dict) else {}
        name = _s(_first(info, "name", "title", default="")) or _s(info.get("series_name")) or ""
        return Series(
            id=_s(series_id) or "",
            name=name,
            provider=self.provider_type,
            source_id=self.source_id,
            source_name=self.source_name,
            category_id=_s(info.get("category_id")),
            cover=_stalker_logo(_first(info, "screenshot_uri", "cover", "logo")),
            description=_s(_first(info, "description", "plot")),
            genre=_s(info.get("genre")),
            seasons=seasons,
            extra=info if isinstance(info, dict) else {},
        )

    def season_episodes(self, series_id: str, season: int) -> List[Episode]:
        data = self._api("series", "get_ordered_list",
                         {"movie_id": series_id, "season": season, "JsHttpRequest": "1-xml"})
        js = self._js(data)
        eps = _parse_episodes(_episode_list(js), series_id=series_id, season=season, provider=self)
        return eps

    # ------------------------------------------------------------------
    # create_link → رابط البث النهائي
    # ------------------------------------------------------------------
    def create_link(self, cmd: str, *, type_: str = "itv",
                    extra_params: Optional[Dict[str, Any]] = None) -> str:
        """
        `type=...&action=create_link&cmd=...` → يعيد `js.cmd` (الرابط النهائي).
        """
        params: Dict[str, Any] = {"cmd": cmd, "JsHttpRequest": "1-xml"}
        if extra_params:
            params.update(extra_params)
        data = self._api(type_, "create_link", params)
        js = self._js(data)
        out_cmd = None
        if isinstance(js, dict):
            out_cmd = _s(js.get("cmd")) or _s(js.get("url")) or _s(js.get("stream_url"))
        elif isinstance(js, str):
            out_cmd = _s(js)
        if not out_cmd:
            raise NotFoundError("Stalker: create_link لم يُعِد رابطاً", provider=self.provider_type)
        return out_cmd

    def resolve_stream_url(self, item_or_cmd: Any, *, type_: Optional[str] = None) -> Optional[str]:
        """
        من عنصر/أمر → رابط بث نهائي. يستخدم `create_link` عند الحاجة.
        """
        cmd = None
        if isinstance(item_or_cmd, MediaItem):
            cmd = item_or_cmd.cmd or item_or_cmd.stream_url
            if item_or_cmd.stream_url and _URL_RE.search(item_or_cmd.stream_url) and not item_or_cmd.cmd:
                return item_or_cmd.stream_url
            if type_ is None:
                type_ = "vod" if item_or_cmd.kind in (MediaKind.MOVIE, MediaKind.EPISODE) else "itv"
        else:
            cmd = _s(item_or_cmd)
        if not cmd:
            return None
        try:
            link = self.create_link(cmd, type_=type_ or "itv")
        except ProviderError:
            link = cmd  # سقوط آمن للأمر الخام
        return extract_stream_url(link) or link

    # ------------------------------------------------------------------
    # معلومات البوابة
    # ------------------------------------------------------------------
    def portal_info(self) -> Dict[str, Any]:
        """handshake + get_profile معاً."""
        self.handshake()
        profile = self.get_profile()
        return {"token": self.token, "profile": profile, "mac": self.mac, "portal": self.portal}


# ---------------------------------------------------------------------------
# أدوات
# ---------------------------------------------------------------------------

def extract_stream_url(cmd: Optional[str]) -> Optional[str]:
    """استخراج أول رابط بث من أمر Stalker (`ffrt http://...`، `ffmpeg http://...`...)."""
    if not cmd:
        return None
    m = _URL_RE.search(cmd)
    if m:
        return m.group(0).rstrip(".,;'\"")
    cmd = cmd.strip()
    return cmd or None


def _stalker_logo(value: Any) -> Optional[str]:
    url = _s(value)
    if not url:
        return None
    # بعض البوابات تُرجع مساراً نسبياً
    return url


def _stalker_categories(js: Any, kind: MediaKind) -> List[Category]:
    out: List[Category] = []
    if isinstance(js, dict):
        items = js.get("data") or js.get("results") or js.get("items") or []
        if isinstance(items, dict):
            items = list(items.values())
        if not isinstance(items, list):
            items = []
    elif isinstance(js, list):
        items = js
    else:
        items = []
    for x in items:
        if not isinstance(x, dict):
            continue
        cid = _s(_first(x, "id", "category_id", "genre_id", default=""))
        name = _s(_first(x, "title", "name", "category_name", default="")) or ""
        out.append(Category(id=cid or name, name=name, kind=kind, extra={k: v for k, v in x.items()}))
    return out


def _parse_duration(value: Any) -> Optional[float]:
    """مدة Stalker قد تكون `MM:SS`/`HH:MM:SS` أو ثوانٍ."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if re.match(r"^\d+$", text):
        return float(text)
    parts = text.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return _to_float(text)
    if len(nums) == 2:
        return float(nums[0] * 60 + nums[1])
    if len(nums) == 3:
        return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    return _to_float(text)


def _episode_list(js: Any) -> List[Dict[str, Any]]:
    if isinstance(js, list):
        return [x for x in js if isinstance(x, dict)]
    if isinstance(js, dict):
        for key in ("episodes", "data", "results", "items"):
            inner = js.get(key)
            if isinstance(inner, list):
                return [x for x in inner if isinstance(x, dict)]
            if isinstance(inner, dict):
                return [v for v in inner.values() if isinstance(v, dict)]
    return []


def _parse_episodes(raw_list: List[Dict[str, Any]], *, series_id: Optional[str],
                    season: Optional[int], provider: "StalkerProvider") -> List[Episode]:
    eps: List[Episode] = []
    for e in raw_list:
        eid = _s(_first(e, "id", "episode_id", default=""))
        num = _to_int(_first(e, "number", "episode_num", "episode", default=None))
        title = _s(_first(e, "name", "title", "series_name", default="")) or (("الحلقة %s" % num) if num else "")
        cmd = _s(_first(e, "cmd", "mc_cmd", default=""))
        eps.append(Episode(
            id=eid or (str(num) if num is not None else ""),
            title=title,
            season=season if season is not None else _to_int(e.get("season")),
            episode=num,
            stream_id=eid,
            stream_url=(extract_stream_url(cmd) if cmd else None),
            duration=_parse_duration(_first(e, "time", "duration", "len")),
            description=_s(_first(e, "description", "plot")),
            logo=_stalker_logo(_first(e, "screenshot_uri", "cover")),
            extra=e,
        ))
    eps.sort(key=lambda x: (x.season or 0, x.episode or 0))
    return eps


def _parse_stalker_series(js: Any, series_id: str, provider: "StalkerProvider") -> List[Season]:
    """يحاول استخراج مواسم + حلقات من أشكال Ministra المختلفة."""
    seasons: List[Season] = []
    if not isinstance(js, dict):
        return seasons
    # شكل: js.seasons = [...] أو js.data = [...] فيه season
    season_items = js.get("seasons")
    if isinstance(season_items, list) and season_items:
        for idx, s in enumerate(season_items, start=1):
            if isinstance(s, dict):
                num = _to_int(_first(s, "season", "number", "id", default=idx)) or idx
                eps = _parse_episodes(_episode_list(s), series_id=series_id, season=num, provider=provider)
                seasons.append(Season(number=num, name=_s(s.get("name")) or "Season %d" % num, episodes=eps, extra=s))
            else:
                num = _to_int(s) or idx
                seasons.append(Season(number=num, name="Season %d" % num, episodes=[]))
    return seasons
