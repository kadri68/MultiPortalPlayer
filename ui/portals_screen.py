# -*- coding: utf-8 -*-
"""
شاشة البوابات والمصادر (ui.portals_screen) — FHD.

تعرض المصادر (Stalker/Xtream/M3U)، المفضلة، ويفتح البحث المتقدم / الإعدادات.
منطق البيانات منفصل وآمن بلا `enigma`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
import os

try:
    from ..models import Source
    from ..config_loader import load_all_sources, load_sources
    from ..storage import Storage, get_writable_data_dir
    from ..m3u_auto import ARABIC_M3U_URL, arabic_m3u_source
    from .base_screen import SafeScreen
    from .crash_logger import log_exception
except ImportError:  # pragma: no cover
    from models import Source  # type: ignore
    from config_loader import load_all_sources, load_sources  # type: ignore
    from storage import Storage, get_writable_data_dir  # type: ignore
    from m3u_auto import ARABIC_M3U_URL, arabic_m3u_source  # type: ignore
    from ui.base_screen import SafeScreen  # type: ignore
    from ui.crash_logger import log_exception  # type: ignore

SKIN_NAME = "portal_fhd.xml"


class PortalScreen(SafeScreen):
    """شاشة البوابات والمصادر."""

    skin_name = SKIN_NAME
    title_text = "MultiPortalPlayer"

    def __init__(self, session: Any = None, *, sources_dir: Optional[str] = None,
                 storage: Optional[Storage] = None, sources: Optional[List[Source]] = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title="MultiPortalPlayer", **kwargs)
        if storage is None:
            try:
                storage = Storage(get_writable_data_dir())
            except Exception as exc:  # noqa: BLE001
                # التخزين فشل، لكن الشاشة تفتح + يُسجّل traceback + MessageBox
                trace = log_exception("PortalScreen default storage", exc)
                try:
                    from .crash_logger import show_error_message
                    show_error_message(session, "PortalScreen default storage", trace)
                except Exception as msg_exc:  # noqa: BLE001
                    log_exception("PortalScreen storage MessageBox", msg_exc)
        self.storage = storage
        if sources_dir is None:
            try:
                sources_dir = os.path.join(get_writable_data_dir(), "sources")
                os.makedirs(sources_dir, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen sources_dir", exc)
        self.sources_dir = sources_dir
        initial_sources = list(sources or [])
        if sources is None and not initial_sources and sources_dir:
            try:
                initial_sources = self.load_sources()
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen load_sources", exc)
                initial_sources = []
        self.sources = _merge_builtin_sources(initial_sources) if sources is None else list(initial_sources)
        self.set_title("MultiPortalPlayer")
        self.refresh()

    # ------------------------------------------------------------------
    def load_sources(self) -> List[Source]:
        if self.sources_dir:
            try:
                self.sources = list(load_all_sources(self.sources_dir))
            except Exception as exc:  # noqa: BLE001
                log_exception("load_sources", exc)
                self.sources = []
        return list(self.sources)

    def set_sources(self, sources: List[Source]) -> None:
        self.sources = _merge_builtin_sources(list(sources))

    # ------------------------------------------------------------------
    def build_model(self) -> Dict[str, Any]:
        """نموذج بيانات الشاشة (بوابات + مفضلة + إجراءات)."""
        try:
            favorites = self.storage.list_favorites(kind="portal") if self.storage else []
            return {
                "title": "MultiPortalPlayer",
                "sources": [s.to_dict() for s in self.sources],
                "source_count": len(self.sources),
                "favorites": [f.to_dict() for f in favorites],
                "actions": ["open", "favorites", "search", "settings", "add_source"],
            }
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.build_model", exc)
            return {"title": "MultiPortalPlayer", "sources": [], "source_count": 0,
                    "favorites": [], "actions": [], "error": str(exc)}

    def refresh(self) -> Dict[str, Any]:
        try:
            self.model = self.build_model()
            rows = [_source_row(s) for s in self.sources]
            if not rows:
                # لا شاشة فارغة حتى لو تعذر تحميل المصادر
                rows = [{"name": "MultiPortalPlayer", "type": "Info", "url": "", "id": "info"}]
                self.model["empty_source_placeholder"] = True
            self.set_items(rows)
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.refresh", exc)
            self.model = {"title": "MultiPortalPlayer", "sources": [], "source_count": 0, "error": str(exc)}
            try:
                self.set_items([{"name": "MultiPortalPlayer", "type": "Error", "url": "see log"}])
            except Exception as list_exc:  # noqa: BLE001
                log_exception("PortalScreen.refresh fallback list", list_exc)
            return self.model

    # ------------------------------------------------------------------
    def toggle_portal_favorite(self, source: Source) -> bool:
        try:
            if not self.storage:
                return False
            try:
                from ..models import Favorite, FavoriteKind  # type: ignore
            except ImportError:
                from models import Favorite, FavoriteKind  # type: ignore
            fav = Favorite(id="", key="portal|%s" % source.id, kind=FavoriteKind.PORTAL, name=source.name,
                           source_id=source.id, source_name=source.name, url=source.url)
            return bool(self.storage.toggle_favorite(fav))
        except Exception as exc:  # noqa: BLE001
            log_exception("toggle_portal_favorite", exc, show_message=True, session=getattr(self, "session", None))
            return False

    # --- ActionMap handlers ------------------------------------------
    def key_ok(self) -> Any:
        try:
            source = self.current_source()
            append_log = None
            if _session_can_open(getattr(self, "session", None)):
                if source is None:
                    _show_message(self.session, "MultiPortalPlayer", "No sources")
                    return None
                try:
                    from .media_screen import MediaScreen  # type: ignore
                except ImportError:
                    from ui.media_screen import MediaScreen  # type: ignore
                items = _source_media_items(source)
                title = getattr(source, "name", "MultiPortalPlayer") or "MultiPortalPlayer"
                result = _open_session(
                    self.session,
                    MediaScreen,
                    items=items,
                    title=title,
                    player_mode="auto",
                )
                self.refresh()
                return result
            self.refresh()
            return source
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_red(self) -> Any:
        try:
            source = self.current_source()
            result = None
            if source is not None:
                result = self.toggle_portal_favorite(source)
                if _session_can_open(getattr(self, "session", None)):
                    _show_message(
                        self.session,
                        "RED المفضلة",
                        "%s\n%s" % (source.name, "أُضيفت/أُزيلت المفضلة" if result else "لم يتم تغيير المفضلة"),
                    )
            else:
                if _session_can_open(getattr(self, "session", None)):
                    _show_message(self.session, "RED المفضلة", "No sources")
                self.refresh()
            return result
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_red", exc, show_message=True, session=getattr(self, "session", None))
            return False

    def key_green(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                _show_message(
                    self.session,
                    "GREEN بحث",
                    "البحث المتقدم\nداخل المصدر / عبر المصادر\nلا عملية شبكة على خيط الواجهة.",
                )
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_yellow(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                _show_message(
                    self.session,
                    "YELLOW إضافة مصدر",
                    "أضف المصادر إلى %s\nStalker / Xtream / M3U / JSON / TXT" % (getattr(self, "sources_dir", "") or "sources"),
                )
                return None
            return self.refresh()   # `add_source` hook؛ handler فعلي وآمن، لا no-op صامت
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_blue(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                _show_message(self.session, "BLUE", "المصدر العربي المدمج + المصادر المحفوظة.")
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                try:
                    from .about_screen import AboutScreen  # type: ignore
                except ImportError:
                    from ui.about_screen import AboutScreen  # type: ignore
                result = _open_session(self.session, AboutScreen)
                return result
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        try:
            self._show_info()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
        return None

    def current_source(self) -> Optional[Source]:
        try:
            if not self.sources:
                return None
            index = 0
            try:
                lst = self["list"]  # type: ignore[index]
                get_index = getattr(lst, "getCurrentIndex", None)
                if callable(get_index):
                    index = int(get_index())
                elif callable(getattr(lst, "getSelectionIndex", None)):
                    index = int(lst.getSelectionIndex())
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen.current_source index", exc)
                index = 0
            if 0 <= index < len(self.sources):
                return self.sources[index]
            return self.sources[0]
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.current_source", exc)
            return None

    def _show_info(self) -> None:
        source = self.current_source()
        text = "No sources" if source is None else "%s\n%s" % (source.name, source.url)
        session = getattr(self, "session", None)
        if session is None or not callable(getattr(session, "open", None)):
            return
        try:
            from Screens.MessageBox import MessageBox
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen._show_info MessageBox import", exc)
            return
        session.open(MessageBox, text[:1800], getattr(MessageBox, "TYPE_INFO", 1))




def _session_can_open(session: Any) -> bool:
    return session is not None and callable(getattr(session, "open", None))


def _open_session(session: Any, screen_cls: Any, *args: Any, **kwargs: Any) -> Any:
    """فتح شاشة Enigma2 آمناً + CrashLogger؛ headless يعيد النموذج للاختبار."""
    if not _session_can_open(session):
        return None
    try:
        append_log = None  # لا يلمس; logging يتم في callers
        return session.open(screen_cls, *args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log_exception("_open_session:%s" % getattr(screen_cls, "__name__", screen_cls), exc,
                      show_message=True, session=session)
        return None


def _source_type_name(source: Source) -> str:
    value = getattr(getattr(source, "type", None), "value", None)
    return str(value or getattr(source, "type", "") or "").lower()


def _source_media_items(source: Source) -> List[Any]:
    """تحميل عناصر المصدر إن وُجدت، بسلوك آمن + logging، من دون فشل شاشة MediaScreen."""
    try:
        stype = _source_type_name(source)
        if stype == "m3u":
            try:
                from ..m3u_auto import M3UAutoUpdater  # type: ignore
            except ImportError:
                from m3u_auto import M3UAutoUpdater  # type: ignore
            url = getattr(source, "url", "") or getattr(source, "m3u_url", "") or ""
            source_id = getattr(source, "id", None)
            source_name = getattr(source, "name", None)
            if not url:
                return []
            cache_path = None
            extra = getattr(source, "extra", None) or {}
            if isinstance(extra, dict):
                cache_path = extra.get("cache_path")
            updater = M3UAutoUpdater(source_url=url, cache_path=cache_path)
            items = updater.items()
            for item in items:
                item.source_id = source_id
                item.source_name = source_name
            return list(items)
    except Exception as exc:  # noqa: BLE001
        log_exception("_source_media_items", exc)
    return []


def _show_message(session: Any, title: str, text: str, msg_type: Optional[int] = None) -> None:
    if not _session_can_open(session):
        return
    try:
        from Screens.MessageBox import MessageBox
    except Exception as exc:  # noqa: BLE001
        log_exception("MessageBox import", exc)
        return
    try:
        session.open(MessageBox, ("%s\n%s" % (title, text))[:1800],
                     getattr(MessageBox, "TYPE_INFO", 1) if msg_type is None else msg_type)
    except Exception as exc:  # noqa: BLE001
        log_exception("MessageBox open", exc, show_message=False)


def _merge_builtin_sources(sources: List[Source]) -> List[Source]:
    """مصادر محفوظة + مصدر M3U عربي مدمج، دون تكرار."""
    out = list(sources or [])
    try:
        builtin = arabic_m3u_source()
        builtin_id = getattr(builtin, "id", "builtin-arabic-m3u")
        builtin_url = getattr(builtin, "url", ARABIC_M3U_URL)
        for source in out:
            if getattr(source, "id", "") == builtin_id:
                return out
            if getattr(source, "url", "") == builtin_url:
                return out
            if getattr(source, "url", "") == ARABIC_M3U_URL:
                return out
        out.append(builtin)
    except Exception as exc:  # noqa: BLE001
        log_exception("_merge_builtin_sources", exc)
    return out


def _source_row(s: Source) -> Dict[str, Any]:
    type_label = {"stalker": "Stalker", "xtream": "Xtream", "m3u": "M3U"}.get(
        s.type.value if hasattr(s.type, "value") else str(s.type), "Unknown")
    return {"name": s.name, "type": type_label, "url": s.url, "enabled": s.enabled, "id": s.id}


__all__ = ["PortalScreen"]
