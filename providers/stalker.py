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

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urljoin

try:
    from ..models import Source, SourceType, is_valid_mac, normalize_mac
    from ..redact import mask_secret, redact_text, redact_url
    from .base import BaseProvider
    from .errors import (AuthenticationError, NetworkError, NotFoundError,
                         ParseError, ProviderError, ProviderTimeoutError)
    from .http_client import DEFAULT_MAX_BYTES, request as http_request
    from .media import Category, Episode, MediaItem, MediaKind, Season, Series
except ImportError:  # pragma: no cover
    from models import Source, SourceType, is_valid_mac, normalize_mac  # type: ignore
    from redact import mask_secret, redact_text, redact_url  # type: ignore
    from providers.base import BaseProvider  # type: ignore
    from providers.errors import (AuthenticationError, NetworkError, NotFoundError,  # type: ignore
                                  ParseError, ProviderError, ProviderTimeoutError)
    from providers.http_client import DEFAULT_MAX_BYTES, request as http_request  # type: ignore
    from providers.media import Category, Episode, MediaItem, MediaKind, Season, Series  # type: ignore

__all__ = ["StalkerProvider"]

_URL_RE = re.compile(r"(?:https?|rtsp|rtmp|rtmps|rtsps|mms|mmsh|udp|rtp)://[^\s'\"<>]+", re.IGNORECASE)
_MAG_UA = "Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
# سقف صفحات الترقيم الكامل (live/vod/series) حماية من بوابات لا تنتهي.
STALKER_MAX_PAGES = 200
_PROTECTED_HEADERS = {"authorization", "cookie"}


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


def _safe_cookie_value(value: Any, default: str, pattern: str) -> str:
    """تنقية قيمة Cookie: قصّ عند أول ``;``/مسافة/سطر، ثم أحرف آمنة فقط."""
    text = _s(value) or default
    text = re.split(r"[;\s\r\n]", text, maxsplit=1)[0]
    text = re.sub(pattern, "", text)
    return text or default


def _safe_language(value: Any) -> str:
    return _safe_cookie_value(value, "en", r"[^A-Za-z0-9_-]")


def _safe_timezone(value: Any) -> str:
    return _safe_cookie_value(value, "Europe/London", r"[^A-Za-z0-9_+\-/]")


_SECRET_KEYS = {"token", "password", "passwd", "pass", "pwd", "api_key",
                "apikey", "auth", "authorization", "cookie", "secret",
                "access_token", "session"}


def _mask_sensitive(obj: Any) -> Any:
    """نسخة منقّحة من بنية (dict/list) للعرض: أسرار مقنّعة وروابط منقّحة."""
    if isinstance(obj, dict):
        return {k: (mask_secret(v) if str(k).strip().lower() in _SECRET_KEYS
                    else _mask_sensitive(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_mask_sensitive(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class StalkerProvider(BaseProvider):
    """مزوّد Stalker / Ministra."""

    provider_type = "stalker"
    max_pages = STALKER_MAX_PAGES  # سقف الترقيم الكامل

    def __init__(self, source: Source, *, timeout: float = 8.0, retries: int = 1,
                 user_agent: Optional[str] = None, verify_tls: bool = True,
                 headers: Optional[Dict[str, str]] = None,
                 mac: Optional[str] = None, token: Optional[str] = None,
                 profile: Optional[str] = None, timezone: Optional[str] = None,
                 language: Optional[str] = None, auto_reauth: bool = True,
                 data_dir: Optional[str] = None,
                 max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        super().__init__(source, timeout=timeout, retries=retries,
                         user_agent=user_agent or _MAG_UA, verify_tls=verify_tls,
                         headers=headers, max_bytes=max_bytes)
        _extra = getattr(source, "extra", {}) or {}
        portal = (_s(getattr(source, "url", None))
                  or _s(getattr(source, "portal", None))
                  or _s(_extra.get("portal")) or _s(_extra.get("host"))
                  or _s(_extra.get("url")))
        if not portal:
            raise ProviderError("Stalker: portal/url مطلوب", provider=self.provider_type)
        self.portal = portal
        normalized_mac = normalize_mac(mac or source.mac)
        if (not normalized_mac or not is_valid_mac(normalized_mac)
                or normalized_mac == "00:00:00:00:00:00"):
            raise AuthenticationError(
                "Stalker: عنوان MAC صالح مطلوب (MAC غائب أو فاسد)؛ "
                "لا يُستخدم أي MAC افتراضي",
                provider=self.provider_type)
        self.mac = normalized_mac
        self.token: Optional[str] = _s(token) or _s(source.token)
        self.profile: Optional[str] = _s(profile) or _s(source.profile)
        self.timezone = _safe_timezone(_s(timezone) or _s(source.timezone))
        self.language = _safe_language(_s(language) or _s(source.language))
        self.auto_reauth = auto_reauth
        self.profile_info: Dict[str, Any] = {}   # نتيجة get_profile
        self.data_dir = data_dir
        self._endpoint_locked = False
        self._tried_endpoints = set()
        self._best_endpoint = None
        self._returned_to_best = False
        self._endpoint_switches = 0
        self._profile_loaded = False
        self._candidates = self._candidate_load_urls(portal)
        cached = self._cached_endpoint()
        if cached and cached in self._candidates:
            self._candidates.remove(cached)
            self._candidates.insert(0, cached)
        self.load_url = self._candidates[0]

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

    @classmethod
    def _candidate_load_urls(cls, portal: str) -> List[str]:
        """مسارات API المعروفة لبوابة بهذه الصيغة، بترتيب الاحتمال."""
        base = portal.strip().rstrip("/")
        low = base.lower()
        # جذر المضيف (scheme://host:port)
        match = re.match(r"^(https?://[^/]+)(/.*)?$", base, re.IGNORECASE)
        root = match.group(1) if match else base
        path = (match.group(2) or "") if match else ""
        if low.endswith(("server/load.php", "portal.php")):
            alt = (base[:-len("server/load.php")] + "portal.php"
                   if low.endswith("server/load.php")
                   else base[:-len("portal.php")] + "server/load.php")
            candidates = [base, alt]
        elif path.lower().rstrip("/").endswith("/stalker_portal/c"):
            candidates = [root + "/stalker_portal/server/load.php",
                          root + "/stalker_portal/portal.php",
                          root + "/server/load.php", root + "/portal.php"]
        elif path.lower().rstrip("/").endswith("/ministra"):
            candidates = [root + "/stalker_portal/server/load.php",
                          root + "/server/load.php", root + "/portal.php",
                          root + "/ministra/server/load.php"]
        elif path and path != "/":
            prefix = base[:-2].rstrip("/") if low.endswith("/c") else base
            candidates = [prefix + "/server/load.php",
                          prefix + "/portal.php",
                          root + "/server/load.php", root + "/portal.php",
                          root + "/stalker_portal/server/load.php"]
        else:
            candidates = [root + "/server/load.php", root + "/portal.php",
                          root + "/stalker_portal/server/load.php",
                          root + "/stalker_portal/portal.php"]
        out: List[str] = []
        for url in candidates:
            if url not in out:
                out.append(url)
        return out

    def _endpoint_cache_path(self) -> Optional[str]:
        if not self.data_dir:
            return None
        return os.path.join(self.data_dir, "stalker_endpoints.json")

    def _cached_endpoint(self) -> Optional[str]:
        path = self._endpoint_cache_path()
        if not path:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            value = data.get(self.portal_root) if isinstance(data, dict) else None
            return value if isinstance(value, str) and value else None
        except Exception:
            return None

    def _remember_endpoint(self) -> None:
        path = self._endpoint_cache_path()
        if not path:
            return
        try:
            data = {}
            try:
                with open(path, encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
            data[self.portal_root] = self.load_url
            os.makedirs(self.data_dir, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.replace(tmp, path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except Exception:
            pass

    def _next_endpoint(self) -> bool:
        """الانتقال لمسار API التالي عند رد HTML أو 404."""
        # مسموح حتى بعد نجاح المصافحة: بوابات تنجح مصافحتها على مسار
        # ثم ترد HTML على طلب المجموعات، فلا يُقفل المسار نهائياً.
        if self._endpoint_switches >= 6:
            return False  # منع التنقل المتكرر بين المسارين
        self._endpoint_switches += 1
        self._tried_endpoints.add(self.load_url)
        for candidate in self._candidates:
            if candidate not in self._tried_endpoints:
                try:
                    from ..ui.crash_logger import append_log
                except ImportError:
                    append_log = None  # type: ignore
                if append_log is not None:
                    from urllib.parse import urlparse as _up
                    append_log("stalker.endpoint",
                               "try path=%s" % _up(candidate).path)
                self.load_url = candidate
                self.token = None
                self._profile_loaded = False
                self._endpoint_locked = False
                return True
        # الرجوع لأفضل مسار نجحت مصافحته مرة أخيرة لجلب القنوات
        if (self._best_endpoint and not self._returned_to_best
                and self._best_endpoint != self.load_url):
            self._returned_to_best = True
            self.load_url = self._best_endpoint
            self.token = None
            self._profile_loaded = False
            self._endpoint_locked = False
            return True
        return False

    def _logo(self, value: Any) -> Optional[str]:
        """شعار: النسبي يُربط بجذر البوابة، والمطلق يبقى كما هو."""
        return _stalker_logo(value, self.portal_root)

    @property
    def portal_root(self) -> str:
        base = self.portal.strip().rstrip("/")
        if base.lower().endswith("/c"):
            base = base[:-2].rstrip("/")
        return base

    def _headers(self) -> Dict[str, str]:
        # language/timezone منقّاة (بلا ; أو أسطر) حتى لا تُحقن كوكيز إضافية.
        cookie = "mac=%s; stb_lang=%s; timezone=%s; adid=%s" % (
            self.mac, _safe_language(self.language),
            _safe_timezone(self.timezone),
            hashlib.md5(self.mac.encode('utf-8')).hexdigest())
        hdrs = {
            "User-Agent": self.user_agent,
            "X-User-Agent": "Model: MAG250; Link: WiFi",
            "Cookie": cookie,
            "Referer": self.portal_root + "/",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
        }
        # base_headers لا تستطيع تجاوز Authorization/Cookie (بأي حالة أحرف).
        for key, value in (self.base_headers or {}).items():
            if str(key).strip().lower() in _PROTECTED_HEADERS:
                continue
            hdrs[key] = value
        hdrs["Cookie"] = cookie
        if self.token:
            hdrs["Authorization"] = "Bearer %s" % self.token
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
        except (ParseError, NotFoundError) as exc:
            # رد HTML أو 404: مسار API خاطئ غالباً؛ جرّب المسار التالي.
            if action not in ("handshake", "get_profile") \
                    and self._next_endpoint():
                self.handshake()
                try:
                    self.get_profile()
                except ProviderError:
                    pass
                return self._api(type_, action, params,
                                 _reauth_done=_reauth_done)
            if isinstance(exc, ParseError):
                raise ParseError(
                    "Stalker: البوابة ردت بصفحة لا ببيانات "
                    "(مسار غير صحيح أو حظر من الخادم)",
                    provider=self.provider_type) from exc
            raise NotFoundError(
                "Stalker: مسار البوابة غير موجود على الخادم (404)",
                provider=self.provider_type) from exc
        except AuthenticationError as exc:
            if self.auto_reauth and not _reauth_done:
                self.handshake()
                return self._api(type_, action, params, _reauth_done=True)
            if getattr(exc, "status", None) == 403:
                raise AuthenticationError(
                    "Stalker: الخادم حظر الحساب أو عنوان MAC (403)",
                    provider=self.provider_type) from exc
            raise
        except ProviderError:
            raise
        # Stalker قد يُرجع خطأ داخل js: إعادة مصادقة واحدة، ثم فشل واضح.
        if isinstance(data, dict):
            js = data.get("js", data)
            if isinstance(js, dict) and js.get("error"):
                if self.auto_reauth and not _reauth_done:
                    self.handshake()
                    return self._api(type_, action, params, _reauth_done=True)
                raise AuthenticationError(
                    "Stalker: خطأ من البوابة: %s" % redact_text(js.get("error")),
                    provider=self.provider_type)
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

    def _paged_items(self, type_: str, action: str,
                     params: Dict[str, Any], page: Optional[int]) -> List[Dict[str, Any]]:
        """عناصر قائمة مرقّمة.

        ``page`` رقم صريح = تلك الصفحة فقط (توافق قديم). ``page=None``
        (الافتراضي الجديد) = جلب كل الصفحات حتى: اكتمال ``total_items``،
        أو صفحة فارغة/أقصر من ``max_page_items``، أو تكرار صفحة كاملة
        (بوابة تتجاهل ``p``)، وبسقف ``max_pages`` (200) صفحة كحد أقصى
        يُعاد بعدها ما جُمع.
        """
        if page is not None:
            page_no = int(page)
            if page_no < 1:
                raise ProviderError("Stalker: رقم الصفحة يجب أن يكون >= 1",
                                    provider=self.provider_type)
            data = self._api(type_, action, dict(params, p=page_no))
            return self._data_list(self._js(data))
        cap = max(1, min(int(getattr(self, "max_pages", STALKER_MAX_PAGES)
                           or STALKER_MAX_PAGES), STALKER_MAX_PAGES))
        collected: List[Dict[str, Any]] = []
        seen_pages = set()
        first_size: Optional[int] = None
        for page_no in range(1, cap + 1):
            data = self._api(type_, action, dict(params, p=page_no))
            js = self._js(data)
            items = self._data_list(js)
            if not items:
                break
            fingerprint = tuple(
                (str(x.get("id")), str(x.get("cmd")), str(x.get("name")))
                for x in items)
            if fingerprint in seen_pages:
                break  # البوابة تتجاهل p وتعيد الصفحة نفسها
            seen_pages.add(fingerprint)
            collected.extend(items)
            total = per_page = None
            if isinstance(js, dict):
                total = _to_int(_first(js, "total_items", "total", "count"))
                per_page = _to_int(_first(js, "max_page_items", "per_page",
                                          "page_size", "limit"))
            if total and len(collected) >= total:
                break
            if page_no == 1 and total and per_page and total > per_page:
                # جلب بقية الصفحات بالتوازي بدل واحدة بعد واحدة.
                import math
                from concurrent.futures import ThreadPoolExecutor
                pages = list(range(2, min(cap, math.ceil(total / per_page)) + 1))
                def _fetch(pno):
                    try:
                        d = self._api(type_, action, dict(params, p=pno))
                        return pno, self._data_list(self._js(d))
                    except Exception:
                        return pno, []
                with ThreadPoolExecutor(max_workers=8) as pool:
                    for _pno, page_items in sorted(pool.map(_fetch, pages)):
                        collected.extend(page_items)
                break
            if per_page and len(items) < per_page:
                break
            if first_size is None:
                first_size = len(items)
            elif total is None and per_page is None and len(items) < first_size:
                break
        return collected

    # ------------------------------------------------------------------
    # المصادقة (MAC + Token + Profile)
    # ------------------------------------------------------------------
    def handshake(self) -> Dict[str, Any]:
        """`type=stb&action=handshake` → يجلب/يجدّد `token`.

        صارم: ``js.error`` فشل مصادقة، وغياب token في الرد فشل مصادقة
        أيضاً (لا نجاح كاذب بتوكن قديم/فارغ).
        """
        data = self._api("stb", "handshake", {"token": self.token or ""},
                         _reauth_done=True)
        js = self._js(data)
        if isinstance(js, dict) and js.get("error"):
            raise AuthenticationError(
                "Stalker: handshake فشل: %s" % redact_text(js.get("error")),
                provider=self.provider_type)
        token = (_s(js.get("token")) or _s(js.get("Token"))) if isinstance(js, dict) else None
        if not token:
            raise AuthenticationError(
                "Stalker: handshake لم يُعِد token صالحاً (تحقق من MAC/البوابة)",
                provider=self.provider_type)
        self.token = token
        if not self._endpoint_locked:
            self._endpoint_locked = True
            self._best_endpoint = self.load_url
            self._remember_endpoint()
        return js

    # alias
    def get_token(self) -> Optional[str]:
        self.handshake()
        return self.token

    def authenticate(self) -> bool:
        """تسلسل دخول MAG كامل: handshake ثم get_profile.

        فتح المجموعات مباشرة دون الملف الشخصي يجعل بوابات كثيرة
        ترد HTML أو 403. فشل الملف الشخصي وحده لا يمنع المحاولة.
        """
        while True:
            try:
                self.handshake()
                if not self._profile_loaded:
                    self.get_profile()
                return True
            except (ParseError, NotFoundError):
                if not self._next_endpoint():
                    raise
            except AuthenticationError as exc:
                if getattr(exc, "status", None) == 403 \
                        and self._next_endpoint():
                    continue
                raise
            except ProviderError:
                # فشل ملف شخصي غير HTML/حظر: جرّب التصفح رغم ذلك
                self._profile_loaded = True
                return True

    def _mag_profile(self) -> str:
        try:
            from ..app_settings import load_settings
        except ImportError:
            try:
                from app_settings import load_settings  # type: ignore
            except ImportError:
                return "MAG250"
        try:
            value = load_settings(getattr(self, "data_dir", None)).get(
                "mag_profile", "auto")
        except Exception:
            return "MAG250"
        return value if value in ("MAG250", "MAG254", "MAG256") else "MAG250"

    def _device_ids(self) -> Dict[str, str]:
        digest = hashlib.sha256(self.mac.encode("utf-8")).hexdigest()
        sn = hashlib.md5(self.mac.encode("utf-8")).hexdigest()[:13].upper()
        return {"sn": sn, "device_id": digest.upper(),
                "device_id2": digest.upper(),
                "signature": hashlib.sha256(
                    (self.mac + sn).encode("utf-8")).hexdigest().upper()}

    def get_profile(self) -> Dict[str, Any]:
        """`type=stb&action=get_profile` ببيانات تعريف جهاز MAG كاملة.

        بوابات كثيرة تحظر (403) أو ترد HTML إن نقصت هذه البيانات،
        وهي ما ترسله تطبيقات Stalker على الأندرويد.
        """
        ids = self._device_ids()
        params = {
            "hd": 1,
            "ver": ("ImageDescription: 0.2.18-r23-250; "
                    "ImageDate: Wed Aug 29 10:49:53 EEST 2018; "
                    "PORTAL version: 5.6.1; API Version: JS API version: 343; "
                    "STB API version: 146; Player Engine version: 0x566"),
            "num_banks": 2,
            "sn": ids["sn"],
            "stb_type": self._mag_profile(),
            "image_version": 218,
            "video_out": "hdmi",
            "device_id": ids["device_id"],
            "device_id2": ids["device_id2"],
            "signature": ids["signature"],
            "auth_second_step": 0,
            "hw_version": "1.7-BD-00",
            "not_valid_token": 0,
            "mac": self.mac,
        }
        if self.profile:
            params["profile"] = self.profile
        data = self._api("stb", "get_profile", params)
        js = self._js(data)
        self.profile_info = js if isinstance(js, dict) else {}
        self._profile_loaded = True
        return self.profile_info

    # ------------------------------------------------------------------
    # المباشر (Live TV)
    # ------------------------------------------------------------------
    def live_categories(self) -> List[Category]:
        try:
            data = self._api("itv", "get_genres")
        except (ParseError, NotFoundError):
            return []  # العناصر تُجلب مباشرة دون مجموعات
        return _stalker_categories(self._js(data), MediaKind.LIVE)

    # alias
    def genres(self) -> List[Category]:
        return self.live_categories()

    def live_streams(self, category_id: Optional[str] = None,
                     page: Optional[int] = None) -> List[MediaItem]:
        """قنوات مباشرة. ``page=None`` (افتراضي) يجلب كل الصفحات (سقف 200)؛
        رقم صريح يجلب تلك الصفحة فقط."""
        params = {"genre": category_id if category_id not in (None, "") else "*",
                  "fav": "0", "sortby": "number", "hd": "1",
                  "JsHttpRequest": "1-xml"}
        return [self._live_from_raw(x)
                for x in self._paged_items("itv", "get_ordered_list", params, page)]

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
            logo=self._logo(_first(x, "logo", "stream_icon", "icon")),
            tvg_id=_s(_first(x, "xmltv_id", "epg_id", "tvg_id")),
            number=_to_int(_first(x, "number", "ch_num", "num")),
            extra={k: v for k, v in x.items()},
        )

    # ------------------------------------------------------------------
    # VOD
    # ------------------------------------------------------------------
    def vod_categories(self) -> List[Category]:
        try:
            data = self._api("vod", "get_categories")
        except (ParseError, NotFoundError):
            return []  # العناصر تُجلب مباشرة دون مجموعات
        return _stalker_categories(self._js(data), MediaKind.MOVIE)

    def vod_streams(self, category_id: Optional[str] = None,
                    page: Optional[int] = None) -> List[MediaItem]:
        """أفلام VOD. ``page=None`` (افتراضي) يجلب كل الصفحات (سقف 200)؛
        رقم صريح يجلب تلك الصفحة فقط."""
        params = {"category": category_id if category_id not in (None, "") else "*",
                  "JsHttpRequest": "1-xml"}
        return [self._vod_from_raw(x)
                for x in self._paged_items("vod", "get_ordered_list", params, page)]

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
            logo=self._logo(_first(x, "screenshot_uri", "cover", "logo", "icon")),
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
        try:
            data = self._api("series", "get_categories")
        except (ParseError, NotFoundError):
            return []  # العناصر تُجلب مباشرة دون مجموعات
        return _stalker_categories(self._js(data), MediaKind.SERIES)

    def series(self, category_id: Optional[str] = None,
               page: Optional[int] = None) -> List[MediaItem]:
        """مسلسلات. ``page=None`` (افتراضي) يجلب كل الصفحات (سقف 200)؛
        رقم صريح يجلب تلك الصفحة فقط."""
        params = {"category": category_id if category_id not in (None, "") else "*",
                  "JsHttpRequest": "1-xml"}
        return [self._series_from_raw(x)
                for x in self._paged_items("series", "get_ordered_list", params, page)]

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
            logo=self._logo(_first(x, "screenshot_uri", "cover", "logo", "icon")),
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
            cover=self._logo(_first(info, "screenshot_uri", "cover", "logo")),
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
        if isinstance(item_or_cmd, Episode):
            # حلقة Stalker: cmd الخام يمر عبر create_link قبل التشغيل.
            cmd = item_or_cmd.cmd or item_or_cmd.stream_url
            if (item_or_cmd.stream_url and _URL_RE.search(item_or_cmd.stream_url)
                    and not item_or_cmd.cmd):
                return item_or_cmd.stream_url
            if type_ is None:
                type_ = "vod"
        elif isinstance(item_or_cmd, MediaItem):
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
        """handshake + get_profile معاً (آمن للعرض/السجل: token مقنّع)."""
        self.handshake()
        profile = self.get_profile()
        return {"token": mask_secret(self.token),
                "profile": _mask_sensitive(profile),
                "mac": self.mac, "portal": redact_url(self.portal)}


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


def _stalker_logo(value: Any, base: Optional[str] = None) -> Optional[str]:
    """شعار مطلق كما هو؛ نسبي (``/logo.png`` أو ``logos/x.png``) يُربط بجذر البوابة."""
    url = _s(value)
    if not url:
        return None
    if url.lower().startswith(("http://", "https://", "data:")):
        return url
    if base:
        return urljoin(base.rstrip("/") + "/", url)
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
            cmd=cmd or None,
            duration=_parse_duration(_first(e, "time", "duration", "len")),
            description=_s(_first(e, "description", "plot")),
            logo=provider._logo(_first(e, "screenshot_uri", "cover")),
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
