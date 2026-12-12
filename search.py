# -*- coding: utf-8 -*-
"""
محرك البحث المتقدم (search).

* البحث بالاسم، النوع/المحتوى (`live`,`movie`,`series`,`episode`,`radio`, أو `all`)،
  التصنيف/الفئة، المجموعة، السنة، التقييم (إن توفّر).
* **داخل مصدر/بوابة واحدة** أو **عبر عدة مصادر** مختارة.
* **خيوط منفصلة** (`run_async`/`ThreadPoolExecutor`) حتى لا تتجمد واجهة Enigma2؛
  أخطاء المصدر لا تُفشل البحث العام (تُجمع في `errors`).
* **فلاتر محفوظة (Saved Filters)** في تخزين منظم JSON ذرّي + آمن للخيوط.

يبني على المرحلة 1 (`Source`,`m3u_parser`) + المرحلة 2 (`providers.*`,`MediaItem`) + المرحلة 3 (`run_async`). Python 3.8+.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Union

try:
    from .models import Source, SourceType
    from .m3u_parser import parse_m3u_file, parse_m3u
    from .providers.media import Category, MediaItem, MediaKind
    from .providers import create_provider
    from .providers.errors import ProviderError
    from .providers.http_client import run_async
    from .redact import read_limited, redact_text, validate_http_url
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from m3u_parser import parse_m3u_file, parse_m3u  # type: ignore
    from providers.media import Category, MediaItem, MediaKind  # type: ignore
    from providers import create_provider  # type: ignore
    from providers.errors import ProviderError  # type: ignore
    from providers.http_client import run_async  # type: ignore
    from redact import read_limited, redact_text, validate_http_url  # type: ignore

__all__ = [
    "SearchQuery", "SearchResult", "SearchSourceError", "SearchEngine",
    "SavedFilter", "SavedFilterStore",
    "filter_items", "match_item", "normalize_kind", "any_kind",
]

ANY_KIND = "all"

# أنواع قابلة للفلترة
_LIVE = MediaKind.LIVE
_MOVIE = MediaKind.MOVIE
_SERIES = MediaKind.SERIES
_EPISODE = MediaKind.EPISODE
_RADIO = MediaKind.RADIO


def normalize_kind(kind: Union[str, MediaKind, None]) -> str:
    if kind is None:
        return ANY_KIND
    if isinstance(kind, MediaKind):
        return kind.value
    t = str(kind).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "all": ANY_KIND, "*": ANY_KIND, "": ANY_KIND, "any": ANY_KIND,
        "live": _LIVE.value, "tv": _LIVE.value, "channel": _LIVE.value, "itv": _LIVE.value,
        "movie": _MOVIE.value, "vod": _MOVIE.value, "film": _MOVIE.value, "movies": _MOVIE.value,
        "series": _SERIES.value, "tv_series": _SERIES.value, "show": _SERIES.value, "serie": _SERIES.value,
        "episode": _EPISODE.value, "ep": _EPISODE.value, "episodes": _EPISODE.value,
        "radio": _RADIO.value, "audio": _RADIO.value,
    }
    return aliases.get(t, ANY_KIND)


def any_kind(kind: Union[str, MediaKind, None]) -> bool:
    return normalize_kind(kind) == ANY_KIND


def _norm(text: Any) -> str:
    return ("" if text is None else str(text)).strip().lower()


def _norm_search(text: str) -> str:
    """تطبيع للبحث (حالة الأحرف + مسافات)."""
    return re.sub(r"\s+", " ", _norm(text))


# ---------------------------------------------------------------------------
# استعلام البحث
# ---------------------------------------------------------------------------

@dataclass
class SearchQuery:
    """فلاتر البحث (قابلة للحفظ والتوسيع)."""
    name: Optional[str] = None                 # البحث بالاسم (substring)
    kind: Union[str, MediaKind] = ANY_KIND     # النوع/المحتوى
    category: Optional[str] = None             # id أو اسم التصنيف
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    group: Optional[str] = None                # المجموعة (M3U group-title)
    year: Optional[Union[int, str]] = None     # السنة إن توفّر
    min_rating: Optional[float] = None         # أدنى تقييم إن توفّر
    max_rating: Optional[float] = None
    language: Optional[str] = None
    source_id: Optional[str] = None            # مصدر واحد
    source_ids: Optional[List[str]] = None     # عدة مصادر
    # قابل للتوسعة مستقبلاً
    extra_filters: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = normalize_kind(self.kind)

    # توافق: alias `query`
    @property
    def query(self) -> Optional[str]:
        return self.name

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SearchQuery":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs = {k: v for k, v in data.items() if k in known}
        if "query" in data and "name" not in kwargs:
            kwargs["name"] = data["query"]
        return cls(**kwargs)


# ---------------------------------------------------------------------------
# المطابقة
# ---------------------------------------------------------------------------

def match_item(item: MediaItem, query: SearchQuery) -> bool:
    """هل يطابق العنصر كل الفلاتر؟"""
    if query is None:
        return True

    # النوع
    if not any_kind(query.kind):
        want = query.kind if isinstance(query.kind, str) else query.kind.value
        want = normalize_kind(want)
        if item.kind.value != want:
            return False

    # الاسم
    if query.name:
        needle = _norm_search(query.name)
        hay = _norm_search(" ".join(filter(None, [item.name, item.tvg_id or "", item.description or "", item.genre or ""])))
        if needle not in hay:
            return False

    # التصنيف/الفئة
    cat_id = query.category_id or query.category
    cat_name = query.category_name or query.category
    if cat_id:
        cid = _norm(cat_id)
        if not (_norm(item.category_id) == cid or _norm(item.category_name) == cid or _norm(item.group) == cid):
            return False
    if cat_name:
        cn = _norm(cat_name)
        if not (cn in _norm(item.category_name) or cn in _norm(item.group) or cn in _norm(item.category_id)):
            return False

    # المجموعة
    if query.group:
        g = _norm(query.group)
        if g not in _norm(item.group) and g not in _norm(item.category_name):
            return False

    # السنة
    if query.year is not None and str(query.year).strip() != "":
        y = str(query.year).strip()
        item_year = (item.year or "").strip()
        if not item_year or y not in item_year[:4]:
            return False

    # التقييم
    if query.min_rating is not None and (item.rating is None or item.rating < float(query.min_rating)):
        return False
    if query.max_rating is not None and (item.rating is None or item.rating > float(query.max_rating)):
        return False

    # اللغة (إن توفّرت)
    if query.language:
        lang = _norm(query.language)
        item_lang = _norm(item.extra.get("language")) + " " + _norm(item.extra.get("tvg_language"))
        if lang not in item_lang:
            return False

    # المصدر
    if query.source_id and item.source_id != query.source_id:
        return False
    if query.source_ids and item.source_id not in query.source_ids:
        return False

    return True


def filter_items(items: Iterable[MediaItem], query: Optional[Union[SearchQuery, Dict[str, Any]]]) -> List[MediaItem]:
    """تصفية قائمة عناصر حسب استعلام."""
    if query is None:
        return list(items)
    if isinstance(query, dict):
        query = SearchQuery.from_dict(query)
    return [it for it in items if match_item(it, query)]


# ---------------------------------------------------------------------------
# نتيجة
# ---------------------------------------------------------------------------

@dataclass
class SearchSourceError:
    source_id: Optional[str]
    source_name: Optional[str]
    error: str


@dataclass
class SearchResult:
    items: List[MediaItem] = field(default_factory=list)
    total: int = 0
    sources_searched: List[str] = field(default_factory=list)
    errors: List[SearchSourceError] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "items": [i.to_dict() for i in self.items],
            "total": self.total,
            "sources_searched": self.sources_searched,
            "errors": [asdict(e) for e in self.errors],
        }


# ---------------------------------------------------------------------------
# المحرك
# ---------------------------------------------------------------------------

class SearchEngine:
    """محرك بحث عبر مزوّدات/مصادر، داخل مصدر أو عبر عدة مصادر، بخيوط."""

    def __init__(self, providers: Optional[List[Any]] = None, *, max_workers: int = 8,
                 per_source_timeout: float = 20.0, **provider_kwargs: Any) -> None:
        self.providers: List[Any] = list(providers or [])
        self.max_workers = int(max_workers)
        self.per_source_timeout = float(per_source_timeout)
        self.provider_kwargs = provider_kwargs

    # -- بناء من مصادر -------------------------------------------------
    @classmethod
    def from_sources(cls, sources: List[Source], *, max_workers: int = 8,
                     per_source_timeout: float = 20.0, **provider_kwargs: Any) -> "SearchEngine":
        providers: List[Any] = []
        for src in sources:
            if not src.enabled:
                continue
            stype = SourceType.from_value(src.type)
            if stype in (SourceType.STALKER, SourceType.XTREAM):
                providers.append(create_provider(src, **provider_kwargs))
            else:
                providers.append(_M3USourceProvider(src))
        return cls(providers, max_workers=max_workers, per_source_timeout=per_source_timeout)

    # -- بحث داخل مزوّد واحد -------------------------------------------
    def search_provider(self, provider: Any, query: SearchQuery) -> List[MediaItem]:
        """جلب من مزوّد واحد وتصفية. يطرح ProviderError عند فشل الجلب."""
        kind = query.kind
        want_all = any_kind(kind)
        items: List[MediaItem] = []

        source_id = getattr(provider, "source_id", None)

        def add(seq: Optional[List[MediaItem]]) -> None:
            for it in seq or []:
                if it.source_id is None:
                    it.source_id = source_id
                items.append(it)

        # M3U provider
        if isinstance(provider, _M3USourceProvider):
            add(provider.items())
            return filter_items(items, _without_source(query))

        # Stalker / Xtream
        if hasattr(provider, "live_streams") and (want_all or kind == _LIVE.value):
            add(provider.live_streams())
        if hasattr(provider, "vod_streams") and (want_all or kind in (_MOVIE.value,)):
            add(provider.vod_streams())
        elif hasattr(provider, "vod_streams") and kind in (_MOVIE.value,):
            add(provider.vod_streams())
        if hasattr(provider, "series") and (want_all or kind == _SERIES.value):
            add(provider.series())
        # بحث خادم إن توفّر (اختياري)
        return filter_items(items, _without_source(query))

    # -- بحث عبر الكل بخيوط --------------------------------------------
    def search(self, query: Union[SearchQuery, Dict[str, Any], None] = None, *,
               providers: Optional[List[Any]] = None, sources: Optional[List[Source]] = None,
               **query_overrides: Any) -> SearchResult:
        if isinstance(query, dict):
            query = SearchQuery.from_dict(query)
        elif query is None:
            query = SearchQuery()
        if query_overrides:
            data = query.to_dict(); data.update(query_overrides); query = SearchQuery.from_dict(data)

        engine = self
        if sources is not None:
            engine = SearchEngine.from_sources(sources, max_workers=self.max_workers,
                                               per_source_timeout=self.per_source_timeout, **self.provider_kwargs)
        active = list(providers if providers is not None else engine.providers)

        # حصر المصادر
        if query.source_id:
            active = [p for p in active if getattr(p, "source_id", None) in (query.source_id, None)] or active
        if query.source_ids:
            active = [p for p in active if getattr(p, "source_id", None) in query.source_ids] or active

        result = SearchResult()
        if not active:
            return result

        result.sources_searched = [getattr(p, "source_id", None) or getattr(p, "source_name", None) or "?" for p in active]

        # خيوط
        collected: List[MediaItem] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(self.max_workers, len(active)))) as ex:
            future_map = {ex.submit(engine.search_provider, p, query): p for p in active}
            for fut in concurrent.futures.as_completed(future_map, timeout=None):
                p = future_map[fut]
                try:
                    collected.extend(fut.result())
                except Exception as exc:  # noqa: BLE001
                    result.errors.append(SearchSourceError(
                        source_id=getattr(p, "source_id", None),
                        source_name=getattr(p, "source_name", None),
                        error=redact_text(exc),
                    ))

        result.items = _dedup(collected)
        result.total = len(result.items)
        return result

    # alias
    def search_across(self, query: Union[SearchQuery, Dict[str, Any], None] = None, **kw: Any) -> SearchResult:
        return self.search(query, **kw)

    def search_async(self, query: Union[SearchQuery, Dict[str, Any], None] = None, *,
                     callback: Optional[Callable[[SearchResult], None]] = None,
                     errback: Optional[Callable[[BaseException], None]] = None,
                     **kwargs: Any) -> concurrent.futures.Future:
        """تشغيل `search` في خيط منفصل."""
        return run_async(self.search, query, callback=callback, errback=errback, **kwargs)


def _without_source(query: SearchQuery) -> SearchQuery:
    """نسخة بدون فلتر مصدر (تصفية المصدر تتم على مستوى المزوّدين)."""
    data = query.to_dict()
    data.pop("source_id", None); data.pop("source_ids", None)
    return SearchQuery.from_dict(data)


def _dedup(items: List[MediaItem]) -> List[MediaItem]:
    seen = set()
    out: List[MediaItem] = []
    for it in items:
        key = (it.source_id or "", it.kind.value, it.id or it.stream_id or it.stream_url or it.name)
        if key in seen:
            continue
        seen.add(key); out.append(it)
    return out


class _M3USourceProvider:
    """مزوّد بسيط لمصدر M3U يحوّل القائمة إلى MediaItem."""
    provider_type = "m3u"

    def __init__(self, source: Source) -> None:
        self.source = source
        self.source_id = source.id
        self.source_name = source.name

    def items(self) -> List[MediaItem]:
        src = self.source
        if not src.url:
            return []
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", src.url):
            # أي مخطط شبكي يمر عبر _fetch_text الذي يرفض غير http/https
            pl = parse_m3u(_fetch_text(src.url))
        else:
            pl = parse_m3u_file(src.url)
        out: List[MediaItem] = []
        for e in pl.entries:
            out.append(MediaItem(
                id=e.tvg_id or e.url, name=e.name, kind=MediaKind.RADIO if e.radio else MediaKind.LIVE,
                provider="m3u", source_id=src.id, source_name=src.name, stream_url=e.url,
                category_name=e.group, group=e.group, logo=e.logo, tvg_id=e.tvg_id,
                extra={"headers": e.headers},
            ))
        return out


MAX_M3U_FETCH_BYTES = 64 * 1024 * 1024


def _fetch_text(url: str, timeout: float = 15.0) -> str:
    """جلب نص M3U: http/https فقط وبحد 64MB."""
    import urllib.request
    url = validate_http_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "MultiPortalPlayer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - مخطط مُتحقق منه
        raw = read_limited(resp, MAX_M3U_FETCH_BYTES)
    return raw.decode("utf-8-sig", errors="replace")


# ---------------------------------------------------------------------------
# الفلاتر المحفوظة (Saved Filters)
# ---------------------------------------------------------------------------

@dataclass
class SavedFilter:
    name: str
    query: Dict[str, Any] = field(default_factory=dict)
    id: Optional[str] = None
    description: Optional[str] = None
    source_ids: Optional[List[str]] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.id:
            self.id = re.sub(r"[^a-zA-Z0-9\u0600-\u06FF]+", "-", (self.name or "filter").strip().lower()).strip("-") or "filter"

    def to_query(self) -> SearchQuery:
        q = dict(self.query or {})
        if self.source_ids is not None:
            q.setdefault("source_ids", self.source_ids)
        return SearchQuery.from_dict(q)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _atomic_write_json(path: str, obj: Any) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, threading.get_ident())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SavedFilterStore:
    """تخزين الفلاتر المحفوظة في JSON ذرّي + آمن للخيوط."""

    def __init__(self, path: str) -> None:
        self.path = os.fspath(path)
        self._lock = threading.RLock()
        self._filters: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        with self._lock:
            self._filters = {}
            if not os.path.exists(self.path):
                return
            try:
                with open(self.path, "r", encoding="utf-8-sig") as fh:
                    data = json.load(fh)
            except (ValueError, OSError):
                return
            items = data.get("filters", data) if isinstance(data, dict) else data
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        f = SavedFilter(**{k: v for k, v in item.items() if k in SavedFilter.__dataclass_fields__})  # type: ignore[attr-defined]
                        self._filters[f.id or f.name] = f.to_dict()
            elif isinstance(items, dict):
                for k, v in items.items():
                    if isinstance(v, dict):
                        self._filters[str(k)] = v

    def _save(self) -> None:
        _atomic_write_json(self.path, {"filters": list(self._filters.values())})

    # CRUD
    def save(self, name: str, query: Union[SearchQuery, Dict[str, Any], None] = None, *,
             id: Optional[str] = None, description: Optional[str] = None,  # noqa: A002
             source_ids: Optional[List[str]] = None, extra: Optional[Dict[str, Any]] = None,
             filter: Optional[SavedFilter] = None) -> SavedFilter:  # noqa: A002
        with self._lock:
            if filter is not None:
                sf = filter
            else:
                q = query.to_dict() if isinstance(query, SearchQuery) else dict(query or {})
                sf = SavedFilter(name=name, query=q, id=id, description=description,
                                 source_ids=source_ids, extra=extra or {})
            self._filters[sf.id or sf.name] = sf.to_dict()
            self._save()
            return sf

    def get(self, id_or_name: str) -> Optional[SavedFilter]:
        with self._lock:
            data = self._filters.get(id_or_name)
            if data is None:
                for v in self._filters.values():
                    if v.get("name") == id_or_name:
                        data = v; break
            return SavedFilter(**{k: v for k, v in data.items() if k in SavedFilter.__dataclass_fields__}) if data else None  # type: ignore[attr-defined]

    def list(self) -> List[SavedFilter]:
        with self._lock:
            return [SavedFilter(**{k: v for k, v in v.items() if k in SavedFilter.__dataclass_fields__}) for v in self._filters.values()]  # type: ignore[attr-defined]

    def update(self, id_or_name: str, **changes: Any) -> Optional[SavedFilter]:
        with self._lock:
            existing = self.get(id_or_name)
            if not existing:
                return None
            data = existing.to_dict(); data.update(changes)
            sf = SavedFilter(**{k: v for k, v in data.items() if k in SavedFilter.__dataclass_fields__})  # type: ignore[attr-defined]
            # أزل المفتاح القديم إن تغيّر
            self._filters.pop(id_or_name, None)
            self._filters.pop(existing.id or existing.name, None)
            self._filters[sf.id or sf.name] = sf.to_dict()
            self._save()
            return sf

    def delete(self, id_or_name: str) -> bool:
        with self._lock:
            existing = self.get(id_or_name)
            if not existing:
                return False
            self._filters.pop(existing.id or existing.name, None)
            self._filters.pop(id_or_name, None)
            self._save()
            return True

    # alias
    def remove(self, id_or_name: str) -> bool:
        return self.delete(id_or_name)
