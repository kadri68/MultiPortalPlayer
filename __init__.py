# -*- coding: utf-8 -*-
"""
MultiPortalPlayer — إضافة Enigma2 متعددة المصادر (Stalker/Xtream/M3U).

- `config_loader` : قراءة/توحيد المصادر والحسابات من JSON و TXT
- `m3u_parser` / `m3u_auto` : قوائم M3U/M3U8 + مصدر عربي مدمج مع cache
- `providers/` : مزوّدا Xtream وStalker/Ministra
- `player/` : روابط التشغيل، استئناف المشاهدة، الترجمة (SubDL بمفتاح من ملف TXT)
- `storage` / `search` : المفضلة والاستئناف والبحث المتقدم
- `redact` : تنقيح الأسرار من الأخطاء والسجلات والعرض
- `ui/` + `skin_fhd/` : واجهات FHD موصولة بالمزوّدين
"""
from __future__ import annotations

__version__ = "1.2.1"

try:
    from .models import (  # noqa: F401
        Source, SourceType, Favorite, FavoriteKind, ResumePoint,
        normalize_mac, is_valid_mac,
    )
    from .config_loader import (  # noqa: F401
        load_sources, load_sources_from_json, load_sources_from_txt,
        load_all_sources, parse_json_sources, parse_txt_sources,
    )
    from .m3u_parser import (  # noqa: F401
        M3UEntry, M3UPlaylist, parse_m3u, parse_m3u_file, load_m3u,
    )
    from .storage import Storage  # noqa: F401
    from .developer import developer_info, DEVELOPER_NAME, DEVELOPER_EMAIL, DEVELOPER_PHONE  # noqa: F401
    from .m3u_auto import arabic_m3u_source, M3UAutoUpdater, ARABIC_M3U_URL, ARABIC_M3U_SOURCE  # noqa: F401
    from .redact import redact_url, redact_text, safe_url_label  # noqa: F401
except ImportError:  # pragma: no cover - تشغيل كوحدات مستقلة خارج الحزمة
    pass

__all__ = [
    "Source", "SourceType", "Favorite", "FavoriteKind", "ResumePoint",
    "normalize_mac", "is_valid_mac",
    "load_sources", "load_sources_from_json", "load_sources_from_txt",
    "load_all_sources", "parse_json_sources", "parse_txt_sources",
    "M3UEntry", "M3UPlaylist", "parse_m3u", "parse_m3u_file", "load_m3u",
    "Storage",
    "developer_info", "DEVELOPER_NAME", "DEVELOPER_EMAIL", "DEVELOPER_PHONE",
    "arabic_m3u_source", "M3UAutoUpdater", "ARABIC_M3U_URL", "ARABIC_M3U_SOURCE",
    "redact_url", "redact_text", "safe_url_label",
    "__version__",
]
