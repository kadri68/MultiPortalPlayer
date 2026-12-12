# -*- coding: utf-8 -*-
"""تنقيح الأسرار وحدود الجلب الآمنة (v1.2.1).

وحدة بلا تبعيات تُستخدم في الأخطاء والسجلات والعرض حتى لا تتسرب كلمات
المرور أو التوكنات أو مفاتيح API عبر روابط Xtream/Stalker/SubDL.
"""
from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

MASK = "***"

_SECRET_PARAMS = {
    "password", "pass", "passwd", "pwd", "token", "api_key", "apikey",
    "api-key", "key", "auth", "authorization", "secret", "access_token",
    "username", "user", "login", "mac", "cookie", "session",
}
# مقاطع مسار Xtream: /live/<user>/<pass>/<id>.ts وأخواتها
_XTREAM_PATH_KINDS = {"live", "movie", "series", "timeshift"}
_URL_RE = re.compile(r"https?://[^\s'\"<>\]\)]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]+")
_KV_RE = re.compile(
    r"(?i)\b(password|passwd|pass|pwd|token|api[_-]?key|auth|secret|"
    r"access[_-]?token|authorization|cookie)\b(\s*[:=]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)


def mask_secret(value: Any) -> str:
    """قناع ثابت لا يكشف أي جزء من السر (ولا طوله الحقيقي بدقة)."""
    return MASK if value else ""


def redact_url(url: Any) -> str:
    """إخفاء بيانات الاعتماد من رابط: userinfo، بارامترات سرية، مسار Xtream."""
    if url is None:
        return ""
    text = str(url)
    if not text:
        return text
    try:
        parts = urlsplit(text)
    except Exception:
        return _KV_RE.sub(lambda m: "%s%s%s" % (m.group(1), m.group(2), MASK), text)
    if not parts.scheme or not parts.netloc:
        # ليست رابطاً كاملاً؛ نقّح أزواج key=value فقط
        return _KV_RE.sub(lambda m: "%s%s%s" % (m.group(1), m.group(2), MASK), text)
    host = parts.hostname or ""
    try:
        port = parts.port
    except Exception:
        port = None
    netloc = host
    if ":" in host and not host.startswith("["):
        netloc = "[%s]" % host
    if port:
        netloc = "%s:%d" % (netloc, port)
    if parts.username or parts.password:
        netloc = "%s@%s" % (MASK, netloc)
    path = parts.path or ""
    segments = path.split("/")
    # /live/<user>/<pass>/... -> /live/***/***/...
    for i, seg in enumerate(segments):
        if seg.lower() in _XTREAM_PATH_KINDS and len(segments) > i + 2:
            for j in (i + 1, i + 2):
                if segments[j]:
                    segments[j] = MASK
            break
    path = "/".join(segments)
    query = ""
    if parts.query:
        pairs = []
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            if k.lower() in _SECRET_PARAMS:
                v = MASK
            pairs.append((k, v))
        query = urlencode(pairs, quote_via=quote, safe="*")
    return urlunsplit((parts.scheme, netloc, path, query, ""))


def redact_text(text: Any) -> str:
    """تنقيح نص حر: روابط، Bearer، وأزواج key=value السرية."""
    if text is None:
        return ""
    out = str(text)
    out = _URL_RE.sub(lambda m: redact_url(m.group(0).rstrip(".,;")), out)
    out = _BEARER_RE.sub("Bearer " + MASK, out)
    out = _KV_RE.sub(lambda m: "%s%s%s" % (m.group(1), m.group(2), MASK), out)
    return out


def safe_url_label(url: Any) -> str:
    """تسمية آمنة للعرض: scheme://host:port فقط، بلا مسار أو استعلام."""
    if not url:
        return ""
    try:
        parts = urlsplit(str(url))
    except Exception:
        return ""
    if not parts.hostname:
        return ""
    scheme = parts.scheme or "http"
    host = parts.hostname
    if ":" in host and not host.startswith("["):
        host = "[%s]" % host
    try:
        port = parts.port
    except Exception:
        port = None
    if port:
        return "%s://%s:%d" % (scheme, host, port)
    return "%s://%s" % (scheme, host)


def validate_http_url(url: Any) -> str:
    """رفض أي مخطط غير http/https قبل الجلب. يعيد الرابط كما هو إن صلح."""
    text = str(url or "").strip()
    try:
        parts = urlsplit(text)
    except Exception as exc:
        raise ValueError("رابط غير صالح") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("يُسمح فقط بروابط http/https: %s" % safe_url_label(text))
    return text


def read_limited(resp: Any, max_bytes: int, chunk_size: int = 65536) -> bytes:
    """قراءة مجزأة بسقف حجم؛ يفحص Content-Length أولاً إن توفر.

    يرفع ValueError عند تجاوز السقف بدل استنزاف ذاكرة الجهاز.
    """
    headers = getattr(resp, "headers", None) or getattr(resp, "info", lambda: None)()
    length = None
    if headers is not None:
        try:
            raw = headers.get("Content-Length") if hasattr(headers, "get") else None
            length = int(raw) if raw not in (None, "") else None
        except Exception:
            length = None
    if length is not None and length > max_bytes:
        raise ValueError("الاستجابة أكبر من الحد المسموح (%d بايت)" % max_bytes)
    chunks = []
    total = 0
    while True:
        chunk = resp.read(chunk_size)
        if not chunk:
            break
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8", "replace")
        total += len(chunk)
        if total > max_bytes:
            raise ValueError("الاستجابة أكبر من الحد المسموح (%d بايت)" % max_bytes)
        chunks.append(chunk)
    return b"".join(chunks)


def read_file_limited(path: str, max_bytes: int) -> bytes:
    """قراءة ملف محلي بسقف حجم."""
    import os
    size = os.path.getsize(path)
    if size > max_bytes:
        raise ValueError("الملف أكبر من الحد المسموح (%d بايت): %s" % (max_bytes, path))
    with open(path, "rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("الملف أكبر من الحد المسموح (%d بايت): %s" % (max_bytes, path))
    return data


__all__ = [
    "MASK", "mask_secret", "redact_url", "redact_text", "safe_url_label",
    "validate_http_url", "read_limited", "read_file_limited",
]
