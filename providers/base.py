# -*- coding: utf-8 -*-
"""
الأساس المشترك لمزوّدات البث (providers.base).

يحمل: `Source` الموحّد، المهلة (timeout)، User-Agent، retries، خيوط،
ومساعدات `run_async`. كل مزوّد يرث منه. متوافق Python 3.8+.
"""
from __future__ import annotations

import concurrent.futures
from typing import Any, Callable, Dict, Optional, TypeVar

try:
    from ..models import Source, SourceType
    from .errors import ProviderError
    from .http_client import DEFAULT_MAX_BYTES, DEFAULT_USER_AGENT, run_async
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from providers.errors import ProviderError  # type: ignore
    from providers.http_client import DEFAULT_MAX_BYTES, DEFAULT_USER_AGENT, run_async  # type: ignore

T = TypeVar("T")


class BaseProvider:
    """الأساس المشترك للمزوّدات."""

    provider_type: str = "unknown"

    def __init__(self, source: Source, *, timeout: float = 15.0, retries: int = 2,
                 user_agent: Optional[str] = None, verify_tls: bool = True,
                 headers: Optional[Dict[str, str]] = None,
                 max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        if source is None:
            raise ProviderError("source مطلوب", provider=self.provider_type)
        self.source = source
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.user_agent = user_agent or source.user_agent or DEFAULT_USER_AGENT
        self.verify_tls = verify_tls
        self.base_headers: Dict[str, str] = dict(headers or {})
        self.max_bytes = int(max_bytes)  # سقف حجم استجابة HTTP (افتراضي 64MB)

    # ------------------------------------------------------------------
    @property
    def source_id(self) -> Optional[str]:
        return self.source.id

    @property
    def source_name(self) -> Optional[str]:
        return self.source.name

    @property
    def provider(self) -> str:
        return self.provider_type

    # ------------------------------------------------------------------
    # طلبات HTTP
    # ------------------------------------------------------------------
    def _request_kwargs(self) -> Dict[str, Any]:
        return {
            "timeout": self.timeout,
            "retries": self.retries,
            "user_agent": self.user_agent,
            "verify_tls": self.verify_tls,
            "provider": self.provider_type,
            "max_bytes": self.max_bytes,
        }

    # ------------------------------------------------------------------
    # خيوط: تنفيذ بلا تجميد الواجهة
    # ------------------------------------------------------------------
    def run_async(self, fn: Callable[..., T], *args: Any,
                  callback: Optional[Callable[[T], None]] = None,
                  errback: Optional[Callable[[BaseException], None]] = None,
                  **kwargs: Any) -> concurrent.futures.Future:
        """تنفيذ دالة المزوّد في خيط منفصل. يُعاد Future."""
        return run_async(fn, *args, callback=callback, errback=errback, **kwargs)

    def call_async(self, method_name: str, *args: Any,
                   callback: Optional[Callable[[T], None]] = None,
                   errback: Optional[Callable[[BaseException], None]] = None,
                   **kwargs: Any) -> concurrent.futures.Future:
        """تنفيذ `self.<method_name>(...)` في خيط منفصل."""
        fn = getattr(self, method_name)
        return run_async(fn, *args, callback=callback, errback=errback, **kwargs)

    # سياق إدارة الموارد
    def close(self) -> None:  # pragma: no cover - للتوسعة
        pass

    def __enter__(self):  # pragma: no cover
        return self

    def __exit__(self, *exc):  # pragma: no cover
        self.close()
        return False


__all__ = ["BaseProvider"]
