# -*- coding: utf-8 -*-
"""استثناءات مزوّدات البث.

كل رسالة/رابط يُنقَّح عند التخزين (لا عند العرض فقط) حتى لا تتسرب
كلمات المرور أو التوكنات عبر ``str(exc)`` أو ``exc.message``/``exc.url``
أو السجلات التي تطبع الاستثناء.
"""
from __future__ import annotations

from typing import Optional

try:
    from ..redact import redact_text, redact_url
except ImportError:  # pragma: no cover - تشغيل كوحدات مستقلة خارج الحزمة
    from redact import redact_text, redact_url  # type: ignore


class ProviderError(Exception):
    """الخطأ الأساسي لأي مزوّد (رسالة ورابط منقّحان دائماً)."""

    def __init__(self, message: str, *, provider: Optional[str] = None,
                 url: Optional[str] = None, status: Optional[int] = None,
                 cause: Optional[BaseException] = None) -> None:
        self.message = redact_text(message)
        super().__init__(self.message)
        self.provider = redact_text(provider) if provider else None
        self.url = redact_url(url) if url else None
        self.status = status
        self.cause = cause

    def __str__(self) -> str:
        # تنقيح ثانٍ احتياطياً لو عُدّلت الحقول بعد الإنشاء.
        parts = [redact_text(self.message)]
        if self.provider:
            parts.append("provider=%s" % redact_text(self.provider))
        if self.status is not None:
            parts.append("status=%s" % self.status)
        if self.url:
            parts.append("url=%s" % redact_url(self.url))
        return " | ".join(parts)


class NetworkError(ProviderError):
    """خطأ شبكة (DNS/اتصال/قراءة)."""


class ProviderTimeoutError(ProviderError):
    """انتهت مهلة الاتصال/القراءة."""


class AuthenticationError(ProviderError):
    """فشل المصادقة (token/MAC/بيانات دخول خاطئة، 401/403)."""


class NotFoundError(ProviderError):
    """المورد غير موجود (404 / فارغ)."""


class ParseError(ProviderError):
    """تعذّر تحليل الاستجابة (JSON غير صالح / شكل غير متوقع)."""


class ProviderUnavailableError(ProviderError):
    """الخادم غير متاح (5xx / مُغلق)."""
