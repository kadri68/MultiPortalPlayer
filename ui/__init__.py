# -*- coding: utf-8 -*-
"""واجهات Enigma2 FHD (مرحلة 4)."""
from __future__ import annotations

try:
    from .base_screen import SafeScreen, ENIGMA2_AVAILABLE  # noqa: F401
    from .portals_screen import PortalScreen  # noqa: F401
    from .media_screen import MediaScreen  # noqa: F401
    from .subtitles_screen import SubtitlesScreen  # noqa: F401
    from .about_screen import AboutScreen  # noqa: F401
except ImportError as exc:  # pragma: no cover
    import sys
    print("[MultiPortalPlayer] UI import failed: %s" % exc, file=sys.stderr)
