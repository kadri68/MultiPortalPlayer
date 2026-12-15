# -*- coding: utf-8 -*-
"""
مزوّدات البث (providers).

المرحلة 2:
- `XtreamProvider` (Xtream Codes): مباشر + VOD + مسلسلات + روابط.
- `StalkerProvider` (Stalker / Ministra): MAC + Token + Profile + handshake + create_link + مباشر + VOD + مسلسلات.

طبقة مشتركة: `BaseProvider`, `http_client` (مهلات/retries/خيوط), `errors`, `media`.
`create_provider(source)` يبني المزوّد المناسب من `Source` الموحّد (المرحلة 1).
"""
from __future__ import annotations

try:
    from ..models import Source, SourceType
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore

from .base import BaseProvider
from .errors import (AuthenticationError, NetworkError, NotFoundError, ParseError,
                     ProviderError, ProviderTimeoutError, ProviderUnavailableError)
from .media import Category, Episode, MediaItem, MediaKind, Season, Series
from .stalker import StalkerProvider
from .xtream import XtreamProvider

__all__ = [
    "BaseProvider", "XtreamProvider", "StalkerProvider", "create_provider",
    "Category", "MediaItem", "MediaKind", "Season", "Episode", "Series",
    "ProviderError", "NetworkError", "ProviderTimeoutError", "AuthenticationError",
    "NotFoundError", "ParseError", "ProviderUnavailableError",
]


def create_provider(source: Source, **kwargs) -> BaseProvider:
    """إنشاء المزوّد المناسب حسب `source.type` (stalker/xtream/...)."""
    stype = SourceType.from_value(getattr(source, "type", SourceType.UNKNOWN))
    if stype is SourceType.XTREAM:
        kwargs.pop("data_dir", None)
        return XtreamProvider(source, **kwargs)
    if stype is SourceType.STALKER:
        return StalkerProvider(source, **kwargs)
    raise ProviderError(
        "لا يوجد مزوّد لنوع المصدر %r (المدعوم حالياً: stalker, xtream)" % (stype.value,),
        provider=stype.value,
    )
