# -*- coding: utf-8 -*-
"""
نقطة دخول إضافة Enigma2 **MultiPortalPlayer**.

يسجّل `PluginDescriptor` قياسياً (`PLUGIN_TYPE_EXTENSION` + `PLUGIN_TYPE_PLUGIN`)
لظهور الإضافة في قائمة الإضافات، مع سقوط آمن عند غياب وحدات `enigma`
(اختبارات سطح مكتب/Termux). المرحلة 4.

يستدعي `main(session)` عند الاختيار.
"""
from __future__ import annotations

import os
from typing import Any, List

try:
    from .developer import DEVELOPER_EMAIL, DEVELOPER_FULL, DEVELOPER_NAME, DEVELOPER_PHONE, developer_info
except ImportError:  # pragma: no cover
    from developer import DEVELOPER_EMAIL, DEVELOPER_FULL, DEVELOPER_NAME, DEVELOPER_PHONE, developer_info  # type: ignore

__version__ = "1.0.0"

PACKAGE_NAME = "MultiPortalPlayer"
DISPLAY_NAME = "MultiPortalPlayer"

# ---------------------------------------------------------------------------
# توافق Enigma2
# ---------------------------------------------------------------------------
try:  # Enigma2
    from Plugins.Plugin import PluginDescriptor  # type: ignore
    ENIGMA2_AVAILABLE = True
except Exception:  # noqa: BLE001
    ENIGMA2_AVAILABLE = False

    class PluginDescriptor:  # type: ignore
        """بديل مصغّر خارج Enigma2 (للاختبار/البناء)."""
        PLUGIN_TYPE_EXTENSION = "extension"
        PLUGIN_TYPE_PLUGIN = "plugin"
        PLUGIN_TYPE_MENU = "menu"
        PLUGIN_TYPE_SERVICE = "service"

        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)


_PLUGIN_TYPE_EXTENSION = getattr(PluginDescriptor, "PLUGIN_TYPE_EXTENSION", "extension")
_PLUGIN_TYPE_PLUGIN = getattr(PluginDescriptor, "PLUGIN_TYPE_PLUGIN", "plugin")

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(_PLUGIN_DIR, "ui", "icon.png")
if not os.path.exists(ICON_PATH):
    ICON_PATH = os.path.join(_PLUGIN_DIR, "icon.png")


def _skin_path(name: str) -> str:
    return os.path.join(_PLUGIN_DIR, "skin_fhd", name)


# ---------------------------------------------------------------------------
# تسجيل
# ---------------------------------------------------------------------------

def Plugins(**kwargs: Any) -> List[PluginDescriptor]:  # noqa: N802 (واجهة Enigma2)
    """Enigma2 يستدعي `Plugins(**kwargs)` ويتوقع قائمة `PluginDescriptor`."""
    return [
        PluginDescriptor(
            name=DISPLAY_NAME,
            description="MultiPortalPlayer — Stalker/Ministra + Xtream + M3U، مفضلة، استئناف، ترجمة (SubDL)، بحث متقدم",
            where=[_PLUGIN_TYPE_EXTENSION, _PLUGIN_TYPE_PLUGIN],
            icon=ICON_PATH if os.path.exists(ICON_PATH) else None,
            fnc=main,
        )
    ]


def main(session: Any = None, **kwargs: Any) -> Any:
    """فتح الشاشة الرئيسية. آمن بلا `enigma`."""
    try:
        from .ui.portals_screen import PortalScreen  # type: ignore
    except ImportError:  # pragma: no cover
        try:
            from ui.portals_screen import PortalScreen  # type: ignore
        except Exception:  # noqa: BLE001
            return None
    try:
        if ENIGMA2_AVAILABLE and session is not None and hasattr(session, "open"):
            session.open(PortalScreen)
            return None
        # بلا Enigma2: أنشئ الشاشة بأمان وأعدها
        screen = PortalScreen(session=session)
        return screen
    except Exception:  # noqa: BLE001
        return None


# alias
def open_main(session: Any = None) -> Any:
    return main(session)


def open_about(session: Any = None) -> Any:
    """فتح شاشة معلومات المطور."""
    try:
        from .ui.about_screen import AboutScreen  # type: ignore
    except ImportError:
        try:
            from ui.about_screen import AboutScreen  # type: ignore
        except Exception:
            return developer_info()
    try:
        if ENIGMA2_AVAILABLE and session is not None and hasattr(session, "open"):
            session.open(AboutScreen); return None
        return AboutScreen(session=session)
    except Exception:
        return developer_info()


__all__ = ["Plugins", "main", "open_main", "open_about", "PluginDescriptor", "ENIGMA2_AVAILABLE", "__version__", "developer_info", "DEVELOPER_NAME", "DEVELOPER_FULL", "DEVELOPER_EMAIL", "DEVELOPER_PHONE"]
