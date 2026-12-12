# -*- coding: utf-8 -*-
"""
مصدر **M3U عربي مدمج + تحديث تلقائي + تخزين مؤقت (cache) آمن**.

* `ARABIC_M3U_URL` : رابط قائمة M3U عربية متجددة (افتراضي iptv-org `languages/ara.m3u`؛ قابل للتغيير/التجاوز).
* `arabic_m3u_source(...)` : `Source(type=m3u)` مدمج افتراضي للقنوات العربية (عام/إخباري/وثائقي...؛ التصفية بالمجموعة لاحقاً).
* `M3UAutoUpdater` : جلب في **خيط منفصل** (لا يحجب الواجهة)، **cache** ذرّي على القرص + ذاكرة،
  `TTL`، **سقوط آمن** عند انقطاع الشبكة/فشل الرابط (يستخدم الـ cache ثم قائمة فارغة)، `refresh_async`.
* `DEFAULT_ARABIC_GROUPS` : أسماء مجموعات عربية شائعة.

Python 3.8+، بدون تبعيات خارجية. لا يُضمن البث الحي للقنوات؛ القائمة تُحدّث من المصدر.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Union

try:
    from .models import Source, SourceType
    from .m3u_parser import M3UPlaylist, parse_m3u, M3UKind, M3UEntry
    from .providers.http_client import run_async, DEFAULT_USER_AGENT
    from .providers.media import MediaItem, MediaKind
    from .redact import read_file_limited, read_limited, redact_text, redact_url, validate_http_url
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from m3u_parser import M3UPlaylist, parse_m3u, M3UKind, M3UEntry  # type: ignore
    from providers.http_client import run_async, DEFAULT_USER_AGENT  # type: ignore
    from providers.media import MediaItem, MediaKind  # type: ignore
    from redact import read_file_limited, read_limited, redact_text, redact_url, validate_http_url  # type: ignore

__all__ = [
    "ARABIC_M3U_URL", "ARABIC_M3U_SOURCE_NAME", "DEFAULT_ARABIC_GROUPS",
    "arabic_m3u_source", "ARABIC_M3U_SOURCE", "M3UAutoUpdater", "AutoUpdateResult",
    "BUILTIN_ARABIC_M3U",
]

# رابط قائمة M3U عربية متجددة (iptv-org). قابل للتغيير/التجاوز.
ARABIC_M3U_URL = "https://iptv-org.github.io/iptv/languages/ara.m3u"
ARABIC_M3U_SOURCE_NAME = "قنوات عربية (M3U متجددة)"

# أسماء مجموعات عربية شائعة (للتصفية لاحقاً؛ القائمة تحتوي مجموعات مثل General/News/Documentary...)
DEFAULT_ARABIC_GROUPS = ["General", "News", "Documentary", "Sports", "Movies", "Kids", "Music", "Religious"]

DEFAULT_TTL_SECONDS = 3600.0
DEFAULT_TIMEOUT = 20.0
MAX_M3U_BYTES = 64 * 1024 * 1024


# ---------------------------------------------------------------------------
# المصدر المدمج
# ---------------------------------------------------------------------------

def arabic_m3u_source(url: Optional[str] = None, name: str = ARABIC_M3U_SOURCE_NAME,
                      cache_path: Optional[str] = None, source_id: Optional[str] = None,
                      ttl_seconds: float = DEFAULT_TTL_SECONDS, **extra: Any) -> Source:
    """`Source(type=m3u)` مدمج افتراضي للقنوات العربية."""
    meta = {
        "builtin": True,
        "language": "ar",
        "auto_update": True,
        "auto_update_ttl_seconds": ttl_seconds,
        "cache_path": cache_path,
        "categories": DEFAULT_ARABIC_GROUPS,
        "region": "arabic",
    }
    meta.update(extra)
    return Source(
        name=name,
        type=SourceType.M3U,
        url=(url or ARABIC_M3U_URL),
        id=source_id or "builtin-arabic-m3u",
        extra=meta,
    )


ARABIC_M3U_SOURCE = arabic_m3u_source()
BUILTIN_ARABIC_M3U = ARABIC_M3U_SOURCE


# ---------------------------------------------------------------------------
# التحديث التلقائي + الـ cache
# ---------------------------------------------------------------------------

@dataclass
class AutoUpdateResult:
    playlist: M3UPlaylist
    source_url: str
    cache_path: Optional[str] = None
    from_cache: bool = False
    updated: bool = False
    error: Optional[str] = None
    fetched_at: Optional[float] = None
    cache_age_seconds: Optional[float] = None


def _atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(os.fspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, threading.get_ident())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text); fh.flush()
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


class M3UAutoUpdater:
    """تحديث M3U تلقائياً في خيط منفصل + cache ذرّي + سقوط آمن."""

    def __init__(self, source_url: str = ARABIC_M3U_URL, cache_path: Optional[str] = None, *,
                 ttl_seconds: float = DEFAULT_TTL_SECONDS, timeout: float = DEFAULT_TIMEOUT,
                 user_agent: Optional[str] = None, retries: int = 1, verify_tls: bool = True,
                 headers: Optional[dict] = None) -> None:
        self.source_url = source_url
        self.cache_path = os.fspath(cache_path) if cache_path else None
        self.ttl_seconds = float(ttl_seconds)
        self.timeout = float(timeout)
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self.retries = int(retries)
        self.verify_tls = verify_tls
        self.headers = dict(headers or {})
        self._memory: Optional[str] = None
        self._memory_at: Optional[float] = None
        self._lock = threading.RLock()

    # -- cache على القرص ----------------------------------------------
    @property
    def _meta_path(self) -> Optional[str]:
        return (self.cache_path + ".meta.json") if self.cache_path else None

    def cache_age_seconds(self) -> Optional[float]:
        """عمر الـ cache بالثواني؛ None إن لا cache."""
        # ذاكرة
        with self._lock:
            if self._memory is not None and self._memory_at is not None:
                return max(0.0, time.time() - self._memory_at)
        # قرص
        meta_path = self._meta_path
        if meta_path and os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as fh:
                    meta = json.load(fh)
                at = float(meta.get("fetched_at") or 0.0)
                return max(0.0, time.time() - at)
            except (ValueError, OSError, TypeError):
                return None
        if self.cache_path and os.path.exists(self.cache_path):
            try:
                return max(0.0, time.time() - os.path.getmtime(self.cache_path))
            except OSError:
                return None
        return None

    def is_stale(self, ttl_seconds: Optional[float] = None) -> bool:
        age = self.cache_age_seconds()
        ttl = self.ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        return age is None or age >= ttl

    def read_cached_text(self) -> Optional[str]:
        with self._lock:
            if self._memory is not None:
                return self._memory
        if self.cache_path and os.path.exists(self.cache_path):
            try:
                raw = read_file_limited(self.cache_path, MAX_M3U_BYTES)
                text = raw.decode("utf-8-sig", errors="replace")
                if text.strip():
                    return text
            except (OSError, ValueError):
                return None
        return None

    def read_cached_playlist(self) -> Optional[M3UPlaylist]:
        text = self.read_cached_text()
        return parse_m3u(text) if text else None

    # -- جلب الشبكة ---------------------------------------------------
    def fetch_text(self) -> str:
        """جلب محتوى M3U: http/https فقط، بحد 64MB، مع retries بسيطة."""
        url = validate_http_url(self.source_url)
        last_exc: Optional[Exception] = None
        attempts = max(1, self.retries + 1)
        import ssl
        ctx = None
        if not self.verify_tls:
            ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        for attempt in range(attempts):
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent, **self.headers})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:  # nosec B310
                    raw = read_limited(resp, MAX_M3U_BYTES)
                try:
                    return raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    return raw.decode("latin-1")
            except ValueError:
                raise  # تجاوز الحجم/مخطط غير مسموح: لا إعادة محاولة
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < attempts - 1:
                    time.sleep(0.3 * (attempt + 1))
        raise RuntimeError("فشل جلب M3U: %s" % redact_text(last_exc))

    # -- التحديث ------------------------------------------------------
    def refresh(self) -> AutoUpdateResult:
        """جلب من الشبكة، تحديث الـ cache، والسقوط على الـ cache عند الفشل."""
        now = time.time()
        try:
            text = self.fetch_text()
            playlist = parse_m3u(text)
            if playlist.kind == M3UKind.HLS_MEDIA and not playlist.entries:
                raise RuntimeError("المحتوى ليس قائمة قنوات M3U صالحة")
            head = text.lstrip("\ufeff").lstrip()[:512].lower()
            if head.startswith(("<!doctype html", "<html")) or "<html" in head:
                raise RuntimeError("المحتوى المجلوب صفحة HTML وليس قائمة M3U")
            if not playlist.entries and "#EXTM3U" not in text.upper():
                # HTML/فارغ/صفحة خطأ: لا نستبدل cache صالحاً بهذا المحتوى
                raise RuntimeError("المحتوى المجلوب ليس قائمة M3U صالحة (لا عناصر ولا #EXTM3U)")
            with self._lock:
                self._memory = text
                self._memory_at = now
            if self.cache_path:
                _atomic_write_text(self.cache_path, text)
                if self._meta_path:
                    _atomic_write_text(self._meta_path, json.dumps(
                        {"fetched_at": now, "url": redact_url(self.source_url), "bytes": len(text.encode("utf-8"))}, ensure_ascii=False))
            return AutoUpdateResult(playlist=playlist, source_url=self.source_url, cache_path=self.cache_path,
                                    from_cache=False, updated=True, error=None, fetched_at=now, cache_age_seconds=0.0)
        except Exception as exc:  # noqa: BLE001
            # سقوط آمن → الـ cache
            cached = self.read_cached_playlist()
            age = self.cache_age_seconds()
            if cached is not None and (cached.entries or cached.header_attrs):
                return AutoUpdateResult(playlist=cached, source_url=self.source_url, cache_path=self.cache_path,
                                        from_cache=True, updated=False, error=redact_text(exc), fetched_at=None, cache_age_seconds=age)
            # لا cache → قائمة فارغة (لا انهيار)
            return AutoUpdateResult(playlist=M3UPlaylist(), source_url=self.source_url, cache_path=self.cache_path,
                                    from_cache=False, updated=False, error=redact_text(exc), fetched_at=None, cache_age_seconds=age)

    # -- تحميل ذكي ----------------------------------------------------
    def load(self, force_refresh: bool = False, allow_network: bool = True, ttl_seconds: Optional[float] = None) -> M3UPlaylist:
        """
        إن كان الـ cache طازجاً → استخدمه؛ وإلا حدّث؛ مع سقوط آمن إلى الـ cache.
        """
        if not force_refresh and not self.is_stale(ttl_seconds):
            cached = self.read_cached_playlist()
            if cached is not None:
                return cached
        if not allow_network:
            return self.read_cached_playlist() or M3UPlaylist()
        return self.refresh().playlist

    def load_result(self, force_refresh: bool = False, allow_network: bool = True) -> AutoUpdateResult:
        if not force_refresh and not self.is_stale():
            cached = self.read_cached_playlist()
            if cached is not None:
                return AutoUpdateResult(playlist=cached, source_url=self.source_url, cache_path=self.cache_path,
                                        from_cache=True, updated=False, cache_age_seconds=self.cache_age_seconds())
        if not allow_network:
            cached = self.read_cached_playlist()
            return AutoUpdateResult(playlist=cached or M3UPlaylist(), source_url=self.source_url,
                                    cache_path=self.cache_path, from_cache=cached is not None)
        return self.refresh()

    # -- خيط منفصل ----------------------------------------------------
    def refresh_async(self, callback: Optional[Callable[[AutoUpdateResult], None]] = None,
                      errback: Optional[Callable[[BaseException], None]] = None) -> concurrent.futures.Future:
        return run_async(self.refresh, callback=callback, errback=errback)

    def load_async(self, callback: Optional[Callable[[M3UPlaylist], None]] = None,
                   errback: Optional[Callable[[BaseException], None]] = None, **kwargs: Any) -> concurrent.futures.Future:
        return run_async(self.load, callback=callback, errback=errback, **kwargs)

    # -- عناصر --------------------------------------------------------
    def items(self, **kwargs: Any) -> List[MediaItem]:
        pl = self.load(**kwargs)
        out: List[MediaItem] = []
        for e in pl.entries:
            out.append(MediaItem(
                id=e.tvg_id or e.url, name=e.name, kind=MediaKind.RADIO if e.radio else MediaKind.LIVE,
                provider="m3u", source_id="builtin-arabic-m3u", source_name=ARABIC_M3U_SOURCE_NAME,
                stream_url=e.url, category_name=e.group, group=e.group, logo=e.logo, tvg_id=e.tvg_id,
                extra={"headers": e.headers, "language": "ar"},
            ))
        return out

    def filter_group(self, group: str, **kwargs: Any) -> List[M3UEntry]:
        g = (group or "").strip().lower()
        return [e for e in self.load(**kwargs).entries if (e.group or "").strip().lower() == g]
