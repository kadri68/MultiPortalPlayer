# -*- coding: utf-8 -*-
"""استثناءات مزوّدات البث."""
from __future__ import annotations

from typing import Optional


class ProviderError(Exception):
    """الخطأ الأساسي لأي مزوّد."""

    def __init__(self, message: str, *, provider: Optional[str] = None,
                 url: Optional[str] = None, status: Optional[int] = None,
                 cause: Optional[BaseException] = None) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.url = url
        self.status = status
        self.cause = cause

    def __str__(self) -> str:  # pragma: no cover
        parts = [self.message]
        if self.provider:
            parts.append("provider=%s" % self.provider)
        if self.status is not None:
            parts.append("status=%s" % self.status)
        if self.url:
            parts.append("url=%s" % self.url)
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
