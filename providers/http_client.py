# -*- coding: utf-8 -*-
"""
عميل HTTP خفيف (urllib، بدون تبعيات) مع:
- **مهلات (timeouts)** للاتصال والقراءة،
- **إعادة المحاولة (retries)** مع backoff للأخطاء المؤقتة/5xx/timeout،
- ترويسات، جسم، JSON،
- تنفيذ **في خيوط منفصلة** عبر `ThreadPoolExecutor` (`run_async`) حتى لا تتجمّد واجهة Enigma2،
- تصنيف الأخطاء إلى `ProviderError` المتخصصة.

متوافق Python 3.8+.
"""
from __future__ import annotations

import concurrent.futures
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, TypeVar

try:
    from ..redact import read_limited, redact_url, validate_http_url
    from .errors import (AuthenticationError, NetworkError, NotFoundError,
                         ParseError, ProviderError, ProviderTimeoutError,
                         ProviderUnavailableError)
except ImportError:  # pragma: no cover
    from redact import read_limited, redact_url, validate_http_url  # type: ignore
    from errors import (AuthenticationError, NetworkError, NotFoundError,  # type: ignore
                        ParseError, ProviderError, ProviderTimeoutError,
                        ProviderUnavailableError)

__all__ = ["Response", "request", "get_json", "get_bytes", "run_async",
           "DEFAULT_USER_AGENT", "DEFAULT_MAX_BYTES"]

DEFAULT_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) MultiPortalPlayer/1.0"
# سقف افتراضي لحجم أي استجابة (قوائم/JSON) حتى لا تستنزف بوابة معادية ذاكرة الجهاز.
DEFAULT_MAX_BYTES = 64 * 1024 * 1024  # 64MB

T = TypeVar("T")

# مجمّع خيوط مشترك للطلبات غير المتزامنة
_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="mpp-http")


@dataclass
class Response:
    """استجابة HTTP مُجرّدة."""
    status: int
    headers: Dict[str, str]
    body: bytes
    url: str

    @property
    def text(self) -> str:
        charset = "utf-8"
        ctype = self.headers.get("Content-Type") or self.headers.get("content-type") or ""
        if "charset=" in ctype:
            charset = ctype.split("charset=", 1)[1].split(";")[0].strip().strip('"') or "utf-8"
        try:
            return self.body.decode(charset)
        except (UnicodeDecodeError, LookupError):
            return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise ParseError("استجابة JSON غير صالحة", url=self.url, cause=exc)


def _classify(exc: Exception, url: str, provider: Optional[str]) -> ProviderError:
    # مهلة
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return ProviderTimeoutError("انتهت المهلة الزمنية", provider=provider, url=url, cause=exc)
    if isinstance(exc, urllib.error.HTTPError):  # مسبقاً URLError؛ يُفحص أولاً
        code = getattr(exc, "code", None)
        return _from_http_status(code, url, provider, cause=exc)
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
            return ProviderTimeoutError("انتهت المهلة الزمنية", provider=provider, url=url, cause=exc)
        return NetworkError("خطأ شبكة: %s" % reason, provider=provider, url=url, cause=exc)
    if isinstance(exc, ssl.SSLError):
        return NetworkError("خطأ SSL/TLS", provider=provider, url=url, cause=exc)
    if isinstance(exc, ProviderError):
        return exc
    return NetworkError("خطأ غير متوقع: %s" % exc, provider=provider, url=url, cause=exc)


def _from_http_status(code: Optional[int], url: str, provider: Optional[str],
                      cause: Optional[BaseException] = None) -> ProviderError:
    if code in (401, 403):
        return AuthenticationError("مصادقة فاشلة (HTTP %s)" % code, provider=provider, url=url, status=code, cause=cause)
    if code == 404:
        return NotFoundError("غير موجود (HTTP 404)", provider=provider, url=url, status=code, cause=cause)
    if code is not None and 500 <= code <= 599:
        return ProviderUnavailableError("الخادم غير متاح (HTTP %s)" % code, provider=provider, url=url, status=code, cause=cause)
    return ProviderError("HTTP %s" % code, provider=provider, url=url, status=code, cause=cause)


def request(url: str, *, method: str = "GET", headers: Optional[Dict[str, str]] = None,
            body: Optional[bytes] = None, timeout: float = 15.0, retries: int = 2,
            backoff: float = 0.4, user_agent: Optional[str] = None,
            verify_tls: bool = True, provider: Optional[str] = None,
            max_bytes: Optional[int] = DEFAULT_MAX_BYTES,
            sleep: Callable[[float], None] = time.sleep) -> Response:
    """طلب HTTP متزامن مع مهلات + إعادة محاولة. يرفع `ProviderError` متخصصاً.

    أمان: يُرفض أي مخطط غير http/https قبل أي اتصال، وتُقرأ الاستجابة
    مجزأة بسقف ``max_bytes`` (افتراضي 64MB، مع فحص Content-Length أولاً).
    كل رسائل الأخطاء والروابط المخزنة منقّحة من الأسرار.
    """
    try:
        url = validate_http_url(url)
    except ValueError as exc:
        raise ProviderError(str(exc), provider=provider, url=url) from exc
    if max_bytes is None:
        max_bytes = DEFAULT_MAX_BYTES
    if int(max_bytes) <= 0:
        raise ProviderError("max_bytes يجب أن يكون موجباً", provider=provider, url=url)
    max_bytes = int(max_bytes)
    hdrs = {"User-Agent": user_agent or DEFAULT_USER_AGENT}
    if headers:
        hdrs.update(headers)
    ctx = None
    if not verify_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    attempts = max(1, retries + 1)
    last_err: Optional[ProviderError] = None

    for attempt in range(attempts):
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:  # nosec B310
                final_url = resp.geturl() or url
                try:
                    validate_http_url(final_url)
                except ValueError as exc:  # إعادة توجيه لمخطط غير مسموح
                    raise ProviderError(str(exc), provider=provider, url=final_url) from exc
                try:
                    raw = read_limited(resp, max_bytes)
                except ValueError as exc:  # تجاوز سقف الحجم: لا إعادة محاولة
                    raise ProviderError(str(exc), provider=provider, url=url) from exc
                resp_headers = {k: v for k, v in resp.headers.items()}
                status = getattr(resp, "status", resp.getcode())
                # الرابط النهائي مخزن منقّحاً (قد يحمل بيانات اعتماد بعد توجيه).
                return Response(status=int(status or 200), headers=resp_headers,
                                body=raw, url=redact_url(final_url))
        except ProviderError:
            raise
        except urllib.error.HTTPError as exc:
            err = _from_http_status(getattr(exc, "code", None), url, provider, cause=exc)
            try:
                exc.close()  # أغلق ملف/مقبس HTTPError (Python 3.14 file-like)
            except Exception:  # noqa: BLE001
                pass
            last_err = err
            # أعد المحاولة لـ 5xx فقط
            if isinstance(err, ProviderUnavailableError) and attempt < attempts - 1:
                sleep(backoff * (attempt + 1))
                continue
            raise err
        except Exception as exc:  # noqa: BLE001
            err = _classify(exc, url, provider)
            last_err = err
            retryable = isinstance(err, (ProviderTimeoutError, NetworkError, ProviderUnavailableError))
            if retryable and attempt < attempts - 1:
                sleep(backoff * (attempt + 1))
                continue
            raise err

    raise last_err or ProviderError("فشل الطلب", provider=provider, url=url)  # pragma: no cover


def get_bytes(url: str, **kwargs: Any) -> bytes:
    return request(url, **kwargs).body


def get_json(url: str, **kwargs: Any) -> Any:
    return request(url, **kwargs).json()


def run_async(fn: Callable[..., T], *args: Any,
              callback: Optional[Callable[[T], None]] = None,
              errback: Optional[Callable[[BaseException], None]] = None,
              **kwargs: Any) -> concurrent.futures.Future:
    """
    تنفيذ `fn` في **خيط منفصل** (لا يحجب الواجهة). يُعاد `Future`.
    اختيارياً `callback(result)` عند النجاح و`errback(error)` عند الفشل.
    """
    def _wrapped() -> T:
        try:
            result = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001
            if errback:
                try:
                    errback(exc)
                except Exception:  # noqa: BLE001
                    pass
            raise
        if callback:
            try:
                callback(result)
            except Exception:  # noqa: BLE001
                pass
        return result

    return _EXECUTOR.submit(_wrapped)


def shutdown_executor(wait: bool = True) -> None:  # pragma: no cover
    _EXECUTOR.shutdown(wait=wait)
