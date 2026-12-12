# -*- coding: utf-8 -*-
"""
شاشة البوابات والمصادر (ui.portals_screen) — FHD.

- تحميل المصادر من مجلد `sources/` ومن مجلد البيانات نفسه
  (`sources.txt`/`accounts.txt`/`portals.txt`/`xtream.txt`/`stalker.txt`).
- YELLOW: إعادة الاستيراد/التحميل مع عرض العدد، وإنشاء قالب
  `accounts.example.txt` (لا يُستورد أبداً) إن لم توجد ملفات مصادر.
- القائمة وINFO: `safe_url_label` فقط، لا رابط كامل ولا أسرار.
- GREEN: بحث بالاسم داخل المصادر. RED: مفضلة مع رسالة أُضيفت/أُزيلت.
- OK: يفتح MediaScreen فوراً بحالة تحميل لأي نوع مصدر؛ التحميل نفسه
  في خيط منفصل داخل MediaScreen.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple
import os

try:
    from ..models import Favorite, FavoriteKind, Source
    from ..config_loader import load_sources
    from ..storage import Storage, get_writable_data_dir
    from ..m3u_auto import ARABIC_M3U_URL, arabic_m3u_source
    from ..player.resume import ResumeManager
    from ..redact import mask_secret, redact_text, safe_url_label
    from .base_screen import SafeScreen, _set_component_text, stop_unmanaged_playback
    from .crash_logger import append_log, log_exception
except ImportError:  # pragma: no cover
    from models import Favorite, FavoriteKind, Source  # type: ignore
    from config_loader import load_sources  # type: ignore
    from storage import Storage, get_writable_data_dir  # type: ignore
    from m3u_auto import ARABIC_M3U_URL, arabic_m3u_source  # type: ignore
    from player.resume import ResumeManager  # type: ignore
    from redact import mask_secret, redact_text, safe_url_label  # type: ignore
    from ui.base_screen import SafeScreen, _set_component_text, stop_unmanaged_playback  # type: ignore
    from ui.crash_logger import append_log, log_exception  # type: ignore

SKIN_NAME = "portal_fhd.xml"

# ملفات تُقرأ من مجلد البيانات نفسه (إضافة إلى مجلد sources/)
DATA_DIR_SOURCE_FILES = ("sources.txt", "accounts.txt", "portals.txt",
                         "xtream.txt", "stalker.txt")
_EXAMPLE_TEMPLATE_NAME = "accounts.example.txt"
_SOURCE_EXTENSIONS = (".json", ".txt", ".list", ".src", ".cfg", ".conf", ".m3u", ".m3u8")
# ملفات لا تُستورد كمصادر أبداً
_NEVER_IMPORT = {_EXAMPLE_TEMPLATE_NAME, "subdl_key.txt"}

_EXAMPLE_TEMPLATE = """\
# ============================================================
#  MultiPortalPlayer — قالب حسابات (مثال فقط، لا يُستورد أبداً)
#  انسخ هذا الملف باسم accounts.txt في مجلد البيانات نفسه،
#  ثم عدّل الأسطر أدناه (أزل # من أول السطر) وضع بياناتك.
#  سطر واحد = مصدر واحد. التعليقات تبدأ بـ #.
# ============================================================
#
# --- Xtream Codes ---
# name=خادمي, type=xtream, server=http://your-xtream.example:8080, username=USERNAME, password=PASSWORD
#
# --- Stalker / Ministra ---
# name=بوابتي, type=stalker, portal=http://your-portal.example/c, mac=00:1A:79:XX:XX:XX
#
# --- M3U ---
# name=قائمتي, type=m3u, url=http://your-server.example/playlist.m3u8
"""


class PortalScreen(SafeScreen):
    """شاشة البوابات والمصادر."""

    skin_name = SKIN_NAME
    title_text = "MultiPortalPlayer"

    def __init__(self, session: Any = None, *, sources_dir: Optional[str] = None,
                 data_dir: Optional[str] = None,
                 storage: Optional[Storage] = None, sources: Optional[List[Source]] = None,
                 provider_factory: Optional[Callable[..., Any]] = None,
                 executor: Any = None, **kwargs: Any) -> None:
        super().__init__(session, title="MultiPortalPlayer", **kwargs)
        self.provider_factory = provider_factory
        self.executor = executor
        self.search_text = ""
        self.last_info = ""
        self.last_media_screen: Any = None
        self._source_files_found = 0
        if data_dir is None and sources_dir:
            # sources_dir تقليدياً <data>/sources؛ مجلد البيانات هو الأب
            data_dir = os.path.dirname(os.path.abspath(sources_dir)) \
                if os.path.basename(os.path.abspath(sources_dir)) == "sources" \
                else os.path.abspath(sources_dir)
        if data_dir is None:
            try:
                data_dir = get_writable_data_dir()
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen data_dir", exc)
                data_dir = None
        self.data_dir = data_dir
        if sources_dir is None and data_dir:
            sources_dir = os.path.join(data_dir, "sources")
            try:
                os.makedirs(sources_dir, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen sources_dir", exc)
        self.source_list_dir = sources_dir
        if storage is None:
            try:
                storage = Storage(data_dir or get_writable_data_dir())
            except Exception as exc:  # noqa: BLE001
                trace = log_exception("PortalScreen default storage", exc)
                try:
                    from .crash_logger import show_error_message
                    show_error_message(session, "PortalScreen default storage", trace)
                except Exception as msg_exc:  # noqa: BLE001
                    log_exception("PortalScreen storage MessageBox", msg_exc)
        self.storage = storage
        if sources is None:
            try:
                loaded, _files = self.collect_sources()
                self.source_list = _merge_builtin_sources(loaded)
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen load_sources", exc)
                self.source_list = _merge_builtin_sources([])
        else:
            self.source_list = list(sources)
        self.set_title("MultiPortalPlayer")
        self.refresh()

    # ------------------------------------------------------------------
    # تحميل المصادر من القرص
    # ------------------------------------------------------------------
    def collect_sources(self) -> Tuple[List[Source], int]:
        """مصادر من مجلد البيانات (الملفات المسماة) + مجلد sources/.

        يعيد (المصادر، عدد ملفات المصادر الموجودة). `accounts.example.txt`
        و`subdl_key.txt` لا يُستوردان أبداً.
        """
        found: List[Source] = []
        files_seen = set()
        file_count = 0

        def _load_file(path: str) -> None:
            nonlocal file_count
            real = os.path.abspath(path)
            if real in files_seen:
                return
            files_seen.add(real)
            file_count += 1
            try:
                found.extend(load_sources(real))
            except Exception as exc:  # noqa: BLE001 - ملف تالف لا يوقف البقية
                log_exception("PortalScreen load source file %s" % os.path.basename(real), exc)

        named_bases = []
        for base in (self.data_dir, self.source_list_dir,
                     os.path.dirname(self.source_list_dir) if self.source_list_dir else None):
            if base and base not in named_bases:
                named_bases.append(base)
        for base in named_bases:
            for name in DATA_DIR_SOURCE_FILES:
                path = os.path.join(base, name)
                if os.path.isfile(path):
                    _load_file(path)

        scan_dirs = []
        for directory in (self.source_list_dir,
                          os.path.join(self.data_dir, "sources") if self.data_dir else None):
            if directory and directory not in scan_dirs:
                scan_dirs.append(directory)
        for directory in scan_dirs:
            if not directory or not os.path.isdir(directory):
                continue
            for entry in sorted(os.listdir(directory)):
                low = entry.lower()
                if low in _NEVER_IMPORT or ".example." in low:
                    continue
                if not low.endswith(_SOURCE_EXTENSIONS):
                    continue
                path = os.path.join(directory, entry)
                if os.path.isfile(path):
                    _load_file(path)

        self._source_files_found = file_count
        return _deduplicate(found), file_count

    def load_sources(self) -> List[Source]:
        """إعادة تحميل المصادر من القرص (+ المصدر المدمج)."""
        loaded, _files = self.collect_sources()
        self.source_list = _merge_builtin_sources(loaded)
        return list(self.source_list)

    def set_sources(self, sources: List[Source]) -> None:
        self.source_list = _merge_builtin_sources(list(sources))
        self.refresh()

    def import_sources(self) -> Dict[str, Any]:
        """YELLOW: إعادة الاستيراد من القرص + رسالة بالعدد (+ قالب عند الحاجة)."""
        loaded, file_count = self.collect_sources()
        self.source_list = _merge_builtin_sources(loaded)
        template_path = None
        if file_count == 0:
            template_path = self._create_example_template()
        message = "تم استيراد %d مصدراً من %d ملف (المجموع %d)" % (
            len(loaded), file_count, len(self.source_list))
        if template_path:
            message += ("\nلا ملفات مصادر بعد؛ أُنشئ قالب %s\n"
                        "انسخه باسم accounts.txt وعدّله ثم اضغط YELLOW"
                        % template_path)
        self.show_message("استيراد المصادر", message)
        self.refresh()
        return {"imported": len(loaded), "files": file_count,
                "total": len(self.source_list), "template": template_path,
                "message": self.last_message}

    def _create_example_template(self) -> Optional[str]:
        if not self.data_dir:
            return None
        path = os.path.join(self.data_dir, _EXAMPLE_TEMPLATE_NAME)
        if os.path.exists(path):
            return path
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_EXAMPLE_TEMPLATE)
            return path
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen example template", exc)
            return None

    # ------------------------------------------------------------------
    # بحث بالاسم
    # ------------------------------------------------------------------
    def set_search(self, text: str) -> Dict[str, Any]:
        self.search_text = (text or "").strip()
        self.refresh()
        return self.model

    def visible_sources(self) -> List[Source]:
        if not self.search_text:
            return list(self.source_list)
        needle = self.search_text.lower()
        return [s for s in self.source_list if needle in (s.name or "").lower()]

    # ------------------------------------------------------------------
    # نموذج/عرض (بلا أسرار)
    # ------------------------------------------------------------------
    def build_model(self) -> Dict[str, Any]:
        try:
            favorites = self.storage.list_favorites(kind="portal") if self.storage else []
            visible = self.visible_sources()
            return {
                "title": "MultiPortalPlayer",
                "sources": [_source_row(s, self._is_favorite(s)) for s in visible],
                "source_count": len(visible),
                "total_source_count": len(self.source_list),
                "search": self.search_text,
                "favorites": [{"name": f.name, "kind": f.kind,
                               "source_name": f.source_name,
                               "url": safe_url_label(f.url)} for f in favorites],
                "message": self.last_message,
                "data_dir": self.data_dir,
                "sources_dir": self.source_list_dir,
                "actions": ["open", "favorites", "search", "import", "subtitles", "about"],
            }
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.build_model", exc)
            return {"title": "MultiPortalPlayer", "sources": [], "source_count": 0,
                    "total_source_count": 0, "favorites": [], "actions": [],
                    "error": redact_text(str(exc))}

    def _on_close(self) -> None:
        """الخروج النهائي: إيقاف خدمة بدأتها الإضافة بلا MoviePlayer واستعادة السابقة."""
        stop_unmanaged_playback(getattr(self, "session", None))

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        try:
            self.model = self.build_model()
            rows = list(self.model["sources"])
            if not rows:
                rows = [{"name": "لا مصادر — ضع accounts.txt في مجلد البيانات واضغط YELLOW",
                         "type": "Info", "url": "", "id": "info"}]
                self.model["empty_source_placeholder"] = True
            self.set_items(rows)
            _set_component_text(self, "title", "MultiPortalPlayer")
            status = self.last_message
            if self.search_text:
                status = "بحث: %s (%d)" % (self.search_text, len(self.visible_sources()))
            _set_component_text(self, "status", status)
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.refresh", exc)
            self.model = {"title": "MultiPortalPlayer", "sources": [], "source_count": 0,
                          "error": redact_text(str(exc))}
            try:
                self.set_items([{"name": "MultiPortalPlayer", "type": "Error", "url": ""}])
            except Exception as list_exc:  # noqa: BLE001
                log_exception("PortalScreen.refresh fallback list", list_exc)
            return self.model

    def _is_favorite(self, source: Source) -> bool:
        if not self.storage:
            return False
        try:
            return bool(self.storage.is_favorite("portal|%s" % source.id))
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen._is_favorite", exc)
            return False

    def toggle_portal_favorite(self, source: Source) -> bool:
        """تبديل مفضلة مصدر؛ يعيد الحالة الجديدة (True = أُضيفت)."""
        if not self.storage:
            return False
        fav = Favorite(id="", key="portal|%s" % source.id, kind=FavoriteKind.PORTAL,
                       name=source.name, source_id=source.id, source_name=source.name,
                       url=safe_url_label(source.url) or None)  # لا أسرار في التخزين
        return bool(self.storage.toggle_favorite(fav))

    def current_source(self) -> Optional[Source]:
        try:
            visible = self.visible_sources()
            if not visible:
                return None
            index = 0
            if getattr(self, "_enigma", False):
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
            if 0 <= index < len(visible):
                return visible[index]
            return visible[0]
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.current_source", exc)
            return None

    # --- ActionMap handlers ------------------------------------------
    def key_cancel(self) -> Any:
        """EXIT من البوابات = خروج نهائي من الإضافة."""
        append_log("portal.exit", "final exit requested")
        return super().key_cancel()

    def key_ok(self) -> Any:
        """OK: فتح MediaScreen فوراً (حالة تحميل) لأي نوع مصدر."""
        try:
            source = self.current_source()
            if source is None:
                self.show_message("MultiPortalPlayer", "لا مصادر")
                self.refresh()
                return None
            try:
                from .media_screen import MediaScreen
            except ImportError:  # pragma: no cover
                from ui.media_screen import MediaScreen  # type: ignore
            kwargs: Dict[str, Any] = {
                "items": [],
                "title": getattr(source, "name", "MultiPortalPlayer") or "MultiPortalPlayer",
                "player_mode": "auto",
                "source": source,
                "provider": None,  # يُنشأ داخل خيط التحميل عبر factory
                "provider_factory": self.provider_factory,
                "storage": self.storage,
                "resume_manager": ResumeManager(self.storage) if self.storage else None,
                "executor": self.executor,
                "data_dir": self.data_dir,
            }
            if _session_can_open(getattr(self, "session", None)):
                result = _open_session(self.session, MediaScreen, **kwargs)
                self.refresh()
                return result
            screen = MediaScreen(session=None, **kwargs)
            self.last_media_screen = screen
            return screen
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_red(self) -> Any:
        """RED: مفضلة المصدر مع رسالة واضحة أُضيفت/أُزيلت."""
        try:
            source = self.current_source()
            if source is None:
                self.show_message("المفضلة", "لا مصادر")
                self.refresh()
                return False
            added = self.toggle_portal_favorite(source)
            self.show_message("المفضلة", "%s: %s" % (
                "أُضيفت إلى المفضلة" if added else "أُزيلت من المفضلة", source.name))
            self.refresh()
            return added
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_red", exc, show_message=True, session=getattr(self, "session", None))
            return False

    def key_green(self, text: Optional[str] = None) -> Any:
        """GREEN: بحث بالاسم داخل المصادر (لوحة مفاتيح على الجهاز إن توفرت)."""
        try:
            if text is not None:
                self.set_search(text)
                self.show_message("بحث", "بحث عن: %s — %d نتيجة" % (
                    self.search_text or "(الكل)", len(self.visible_sources())))
                self.refresh()
                return self.model
            if _session_can_open(getattr(self, "session", None)):
                try:
                    from Screens.VirtualKeyBoard import VirtualKeyBoard  # type: ignore
                    self.session.openWithCallback(  # type: ignore[attr-defined]
                        lambda value: None if self.is_closed else self.key_green(value or ""),
                        VirtualKeyBoard, title="بحث بالاسم", text=self.search_text)
                    return None
                except Exception as exc:  # noqa: BLE001
                    log_exception("PortalScreen VirtualKeyBoard", exc)
            # بلا لوحة مفاتيح: تبديل إلغاء البحث الحالي مع رسالة توضيحية
            if self.search_text:
                self.set_search("")
                self.show_message("بحث", "أُلغي البحث؛ كل المصادر ظاهرة")
            else:
                self.show_message("بحث", "بحث بالاسم داخل المصادر")
            self.refresh()
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_yellow(self) -> Any:
        """YELLOW: إعادة استيراد/تحميل المصادر من القرص وعرض العدد."""
        try:
            return self.import_sources()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_blue(self) -> Any:
        """BLUE: شاشة الترجمة وحالة مفتاح SubDL."""
        try:
            try:
                from .subtitles_screen import SubtitlesScreen
            except ImportError:  # pragma: no cover
                from ui.subtitles_screen import SubtitlesScreen  # type: ignore
            if _session_can_open(getattr(self, "session", None)):
                return _open_session(self.session, SubtitlesScreen,
                                     data_dir=self.data_dir, storage=self.storage)
            return SubtitlesScreen(session=None, data_dir=self.data_dir, storage=self.storage)
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                try:
                    from .about_screen import AboutScreen
                except ImportError:  # pragma: no cover
                    from ui.about_screen import AboutScreen  # type: ignore
                return _open_session(self.session, AboutScreen)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        """INFO: تفاصيل المصدر بتسمية مضيف آمنة فقط وبيانات مقنّعة."""
        try:
            source = self.current_source()
            if source is None:
                text = "لا مصادر"
            else:
                lines = [source.name,
                         "النوع: %s" % _source_type_name(source),
                         "الخادم: %s" % (safe_url_label(source.url) or "-")]
                if getattr(source, "mac", None):
                    lines.append("MAC: %s" % mask_secret(source.mac))
                if getattr(source, "username", None):
                    lines.append("المستخدم: %s" % mask_secret(source.username))
                text = redact_text("\n".join(lines))
            self.last_info = text
            self.show_message("تفاصيل المصدر", text)
            self.refresh()
            return text
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
            return None


def _session_can_open(session: Any) -> bool:
    return session is not None and callable(getattr(session, "open", None))


def _open_session(session: Any, screen_cls: Any, *args: Any, **kwargs: Any) -> Any:
    if not _session_can_open(session):
        return None
    try:
        return session.open(screen_cls, *args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log_exception("_open_session:%s" % getattr(screen_cls, "__name__", screen_cls), exc,
                      show_message=True, session=session)
        return None


def _source_type_name(source: Source) -> str:
    value = getattr(getattr(source, "type", None), "value", None)
    return str(value or getattr(source, "type", "") or "").lower()


def _deduplicate(sources: List[Source]) -> List[Source]:
    try:
        try:
            from ..config_loader import deduplicate_sources
        except ImportError:  # pragma: no cover
            from config_loader import deduplicate_sources  # type: ignore
        return list(deduplicate_sources(sources))
    except Exception as exc:  # noqa: BLE001
        log_exception("PortalScreen deduplicate", exc)
        return list(sources)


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


def _source_row(s: Source, is_favorite: bool = False) -> Dict[str, Any]:
    type_label = {"stalker": "Stalker", "xtream": "Xtream", "m3u": "M3U"}.get(
        _source_type_name(s), "Unknown")
    # القائمة تعرض تسمية المضيف الآمنة فقط — لا مسار/استعلام/أسرار
    return {"name": s.name, "type": type_label, "url": safe_url_label(s.url),
            "enabled": s.enabled, "id": s.id, "is_favorite": bool(is_favorite)}


__all__ = ["PortalScreen", "DATA_DIR_SOURCE_FILES"]
