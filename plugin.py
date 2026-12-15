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
    from .redact import redact_text
    from .ui.crash_logger import append_log, log_exception, show_error_message
except ImportError:  # pragma: no cover
    from developer import DEVELOPER_EMAIL, DEVELOPER_FULL, DEVELOPER_NAME, DEVELOPER_PHONE, developer_info  # type: ignore
    from redact import redact_text  # type: ignore
    from ui.crash_logger import append_log, log_exception, show_error_message  # type: ignore

__version__ = "2.8.0"

PACKAGE_NAME = "MultiPortalPlayer"
DISPLAY_NAME = "MultiPortalKadripro"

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
        # OpenATV names
        WHERE_EXTENSIONSMENU = 1
        WHERE_PLUGINMENU = 3
        WHERE_MAINMENU = 2
        # Legacy aliases
        PLUGIN_TYPE_EXTENSION = 1
        PLUGIN_TYPE_PLUGIN = 3
        PLUGIN_TYPE_MENU = 5
        PLUGIN_TYPE_SERVICE = 8

        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)


# OpenATV (الإصدارات الحالية): WHERE_EXTENSIONSMENU / WHERE_PLUGINMENU
# توافق خلفي: PLUGIN_TYPE_EXTENSION / PLUGIN_TYPE_PLUGIN (إن وُجدت في بنية أقدم)
if hasattr(PluginDescriptor, "WHERE_EXTENSIONSMENU"):
    _PLUGIN_TYPE_EXTENSION = getattr(PluginDescriptor, "WHERE_EXTENSIONSMENU")
else:  # pragma: no cover
    _PLUGIN_TYPE_EXTENSION = getattr(PluginDescriptor, "PLUGIN_TYPE_EXTENSION", 1)

if hasattr(PluginDescriptor, "WHERE_PLUGINMENU"):
    _PLUGIN_TYPE_PLUGIN = getattr(PluginDescriptor, "WHERE_PLUGINMENU")
else:  # pragma: no cover
    _PLUGIN_TYPE_PLUGIN = getattr(PluginDescriptor, "PLUGIN_TYPE_PLUGIN", 3)

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))

# أيقونة الإضافة (OpenATV `PluginDescriptor.icon` = اسم ملف داخل مجلد الإضافة)
ICON_NAME = "plugin.png"
ICON_PATH = os.path.join(_PLUGIN_DIR, ICON_NAME)


def _skin_path(name: str) -> str:
    return os.path.join(_PLUGIN_DIR, "skin_fhd", name)


# ---------------------------------------------------------------------------
# تسجيل
# ---------------------------------------------------------------------------

def _show_in_main_menu() -> bool:
    try:
        import json
        import os
        for folder in ("/etc/enigma2/MultiPortalPlayer",):
            path = os.path.join(folder, "app_settings.json")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    return bool(json.load(fh).get("show_in_main_menu", True))
    except Exception as exc:
        append_log('main menu setting', str(exc))
    return True


def Plugins(**kwargs: Any) -> List[PluginDescriptor]:  # noqa: N802 (واجهة Enigma2)
    """Enigma2 يستدعي `Plugins(**kwargs)` ويتوقع قائمة `PluginDescriptor`."""
    descriptors = [
        PluginDescriptor(
            name=DISPLAY_NAME,
            description="MultiPortalKadripro — Stalker/Ministra + Xtream + M3U، مفضلة، استئناف، ترجمة (SubDL)، بحث متقدم",
            where=[_PLUGIN_TYPE_EXTENSION, _PLUGIN_TYPE_PLUGIN],
            icon=ICON_NAME,
            fnc=main,
        )
    ]
    if _show_in_main_menu():
        try:
            descriptors.append(PluginDescriptor(
                name=DISPLAY_NAME,
                description="MultiPortalKadripro",
                where=[getattr(PluginDescriptor, "WHERE_MENU", 2)],
                icon=ICON_NAME,
                fnc=main_menu,
            ))
        except Exception as exc:
            append_log('main menu descriptor', str(exc))
    return descriptors

def main_menu(menuid: Any = None, **kwargs: Any) -> Any:
    """مدخل القائمة الرئيسية: WHERE_MENU يستدعي هذه الدالة بمعرف القائمة."""
    if menuid != "mainmenu":
        return []
    return [(DISPLAY_NAME, main, "multiportalplayer", 1)]



def main(session: Any = None, **kwargs: Any) -> Any:
    """
    فتح الشاشة الرئيسية. آمن بلا `enigma`، **مع CrashLogger فوري**.

    أي استثناء في import/session.open/إنشاء الشاشة يُكتب كاملاً traceback إلى
    `/tmp/MultiPortalPlayer_error.log` ويظهر `Screens.MessageBox` إن توفّر،
    ولا يُبتلع بصمت.
    """
    # لا kwargs خاماً في السجل أبداً: أسماء المفاتيح فقط + قيم منقّحة
    append_log(
        "main called",
        "session=%s ENIGMA2_AVAILABLE=%s kwargs=%s version=%s" % (
            type(session).__name__ if session is not None else None,
            ENIGMA2_AVAILABLE,
            redact_text(repr({key: "***" for key in kwargs})),
            __version__,
        ),
    )

    try:
        try:
            from .ui.portals_screen import PortalScreen  # type: ignore
        except ImportError:  # pragma: no cover
            from ui.portals_screen import PortalScreen  # type: ignore
    except Exception as exc:  # noqa: BLE001
        trace = log_exception("main import PortalScreen", exc)
        show_error_message(session, "main import PortalScreen", trace)
        return None

    try:
        if session is not None and hasattr(session, "open"):
            session.open(PortalScreen)
            return None
        screen = PortalScreen(session=session)
        return screen
    except Exception as exc:  # noqa: BLE001
        trace = log_exception("main session.open PortalScreen", exc)
        show_error_message(session, "main session.open PortalScreen", trace)
        return None


# alias
def open_main(session: Any = None) -> Any:
    return main(session)


def open_about(session: Any = None) -> Any:
    """فتح شاشة معلومات المطور، مع تسجيل أي استثناء."""
    try:
        try:
            from .ui.about_screen import AboutScreen  # type: ignore
        except ImportError:
            from ui.about_screen import AboutScreen  # type: ignore
    except Exception as exc:  # noqa: BLE001
        trace = log_exception("open_about import", exc)
        show_error_message(session, "open_about import", trace)
        return None
    try:
        if ENIGMA2_AVAILABLE and session is not None and hasattr(session, "open"):
            session.open(AboutScreen); return None
        return AboutScreen(session=session)
    except Exception as exc:  # noqa: BLE001
        trace = log_exception("open_about session.open", exc)
        show_error_message(session, "open_about session.open", trace)
        return None


__all__ = ["Plugins", "main", "open_main", "open_about", "PluginDescriptor", "ENIGMA2_AVAILABLE", "__version__", "developer_info", "DEVELOPER_NAME", "DEVELOPER_FULL", "DEVELOPER_EMAIL", "DEVELOPER_PHONE"]
