# -*- coding: utf-8 -*-
"""
قائمة/شاشة التحكم بالترجمة (ui.subtitles_screen) — FHD.

- حالة مفتاح SubDL ظاهرة (موجود مقنّع `***` / غير موجود مع إرشاد
  ملف `subdl_key.txt`) عبر `load_subdl_api_key` إن توفرت (استيراد دفاعي).
- GREEN يعيد قراءة المفتاح من الملف ويحدّث الحالة.
- اختيار مسار ترجمة مدمجة/خارجية، تأخير/حجم/لون/موضع، تفعيل/تعطيل.
لا يُعرض المفتاح الخام أبداً. آمن بلا `enigma`.
"""
from __future__ import annotations

import inspect
import os
from typing import Any, Callable, Dict, List, Optional

try:
    from ..player.subtitles import (EmbeddedSubtitle, SubtitleSettings, SubtitleTrack,
                                    SubDLClient, SubtitleSource, SubtitleSettingsStore, apply_settings_to_srt)
    from ..redact import mask_secret, redact_text
    from .base_screen import SafeScreen, _set_component_text
    from .crash_logger import log_exception
except ImportError:  # pragma: no cover
    from player.subtitles import (EmbeddedSubtitle, SubtitleSettings, SubtitleTrack,  # type: ignore
                                  SubDLClient, SubtitleSource, SubtitleSettingsStore, apply_settings_to_srt)
    from redact import mask_secret, redact_text  # type: ignore
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore
    from ui.crash_logger import log_exception  # type: ignore

SKIN_NAME = "subtitles_fhd.xml"
_POSITIONS = ["bottom", "middle", "top"]


def _defensive_key_loader() -> Optional[Callable[..., Any]]:
    """`load_subdl_api_key` من player.subtitles إن وُجدت (واجهة زميل)."""
    try:
        try:
            from ..player import subtitles as subtitles_module
        except ImportError:  # pragma: no cover
            from player import subtitles as subtitles_module  # type: ignore
        loader = getattr(subtitles_module, "load_subdl_api_key", None)
        return loader if callable(loader) else None
    except Exception as exc:  # noqa: BLE001
        log_exception("SubtitlesScreen load_subdl_api_key import", exc)
        return None


class SubtitlesScreen(SafeScreen):
    """شاشة الترجمة."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, *, settings: Optional[SubtitleSettings] = None,
                 tracks: Optional[List[SubtitleTrack]] = None, subdl: Optional[SubDLClient] = None,
                 media_title: Optional[str] = None, title: Optional[str] = None,
                 data_dir: Optional[str] = None, storage: Any = None,
                 key_loader: Optional[Callable[..., Any]] = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title="الترجمة", **kwargs)
        self.settings = settings or SubtitleSettings()
        self.tracks: List[SubtitleTrack] = list(tracks or [])
        self.subdl = subdl
        self.media_title = media_title or title or ""
        self.data_dir = data_dir or getattr(storage, "storage_dir", None)
        self.storage = storage
        self._key_loader = key_loader
        self._loaded_key = ""
        self.subdl_key_present = False
        self.subtitle_settings_store = None
        self.search_results: List[Any] = []
        self.set_title("الترجمة")
        self.refresh_subdl_key_status()
        self.refresh()

    # ------------------------------------------------------------------
    # حالة مفتاح SubDL
    # ------------------------------------------------------------------
    def _read_key(self) -> str:
        loader = self._key_loader or _defensive_key_loader()
        if loader is not None:
            try:
                params = [p for p in inspect.signature(loader).parameters.values()
                          if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD,
                                        p.VAR_POSITIONAL)]
            except (TypeError, ValueError):
                params = [True]
            # مرّر مجلد البيانات إن قبلته الواجهة، وإلا بلا وسائط
            value = loader(self.data_dir) if params and self.data_dir else loader()
            return str(value or "").strip()
        # سقوط آمن إن غابت الواجهة: ملف subdl_key.txt في مجلد البيانات
        if self.data_dir:
            path = os.path.join(self.data_dir, "subdl_key.txt")
            try:
                with open(path, "r", encoding="utf-8-sig") as fh:
                    for line in fh:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            return line.split("=", 1)[-1].strip().strip("\"'")
            except OSError as exc:
                log_exception("SubtitlesScreen subdl_key.txt read", exc)
        return str(getattr(self.settings, "subdl_api_key", "") or "").strip()

    def refresh_subdl_key_status(self) -> Dict[str, Any]:
        """إعادة قراءة المفتاح (من ملف TXT) وتحديث الحالة المقنّعة."""
        try:
            self._loaded_key = self._read_key()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen refresh_subdl_key_status", exc)
            self._loaded_key = ""
        self.subdl_key_present = bool(self._loaded_key)
        return {"present": self.subdl_key_present,
                "masked": mask_secret(self._loaded_key),
                "status": self.subdl_key_status()}

    def subdl_key_status(self) -> str:
        if self.subdl_key_present:
            return "مفتاح SubDL: موجود (%s)" % mask_secret(self._loaded_key)
        where = self.data_dir or "مجلد بيانات الإضافة"
        return ("مفتاح SubDL: غير موجود — ضع مفتاحك في ملف subdl_key.txt "
                "داخل %s ثم اضغط GREEN" % where)

    # ------------------------------------------------------------------
    def set_tracks(self, tracks: List[SubtitleTrack]) -> None:
        self.tracks = list(tracks)
        self.refresh()

    def set_embedded(self, embedded: List[EmbeddedSubtitle]) -> None:
        try:
            from ..player.subtitles import collect_tracks
        except ImportError:  # pragma: no cover
            from player.subtitles import collect_tracks  # type: ignore
        self.tracks = collect_tracks(embedded=embedded, extra_tracks=self.tracks)
        self.refresh()

    # ------------------------------------------------------------------
    # SubDL
    # ------------------------------------------------------------------
    def search_subdl(self, title: str, *, language: Optional[str] = None, year=None,
                     season_number=None, episode_number=None, type: Optional[str] = None) -> List[Any]:  # noqa: A002
        if self.subdl is None and not self.subdl_key_present \
                and not getattr(self.settings, "subdl_api_key", None):
            return []  # بلا مفتاح: لا عملية شبكة
        client = self.subdl or self.make_subdl()
        self.search_results = client.search_subtitles(
            title=title, language=language or self.settings.language, year=year,
            season_number=season_number, episode_number=episode_number, type=type)
        return self.search_results

    def make_subdl(self, **kwargs: Any) -> SubDLClient:
        """إنشاء عميل SubDL بالمفتاح المحمّل من الملف (بلا مفتاح افتراضي)."""
        if "api_key" not in kwargs and self._loaded_key:
            kwargs["api_key"] = self._loaded_key
        elif "api_key_file" not in kwargs and self.data_dir:
            kwargs["api_key_file"] = self.data_dir  # يقرأ subdl_key.txt منه
        from_settings = getattr(SubDLClient, "from_settings", None)
        if callable(from_settings):
            try:
                return from_settings(self.settings, **kwargs)
            except TypeError as exc:
                log_exception("SubtitlesScreen SubDLClient.from_settings", exc)
        return SubDLClient(**kwargs)

    def set_subdl_api_key(self, api_key) -> None:
        self.settings.subdl_api_key = api_key or None
        self._loaded_key = str(api_key or "").strip()
        self.subdl_key_present = bool(self._loaded_key)
        if self.subtitle_settings_store:
            self.subtitle_settings_store.set_subdl_api_key(api_key)
        self.refresh()

    def make_subdl_and_search(self, title: str, **kwargs: Any) -> List[Any]:
        client = self.subdl or self.make_subdl()
        return client.search_subtitles(
            title=title,
            language=self.settings.subdl_language or self.settings.language, **kwargs)

    # ------------------------------------------------------------------
    # خصائص الترجمة
    # ------------------------------------------------------------------
    def toggle(self) -> bool:
        self.settings.enabled = not self.settings.enabled
        self.refresh(); return self.settings.enabled

    def set_language(self, lang: str) -> None:
        self.settings.set_language(lang); self.refresh()

    def adjust_delay_ms(self, delta_ms: int) -> int:
        self.settings.set_delay_ms(self.settings.delay_ms + int(delta_ms))
        self.refresh(); return self.settings.delay_ms

    def set_delay_ms(self, ms: int) -> None:
        self.settings.set_delay_ms(ms); self.refresh()

    def adjust_font_size(self, delta: int) -> int:
        self.settings.set_font_size(self.settings.font_size + int(delta))
        self.refresh(); return self.settings.font_size

    def set_font_size(self, size: int) -> None:
        self.settings.set_font_size(size); self.refresh()

    def set_color(self, color, custom_hex=None) -> None:
        self.settings.set_color(color, custom_hex); self.refresh()

    def set_position(self, position) -> None:
        self.settings.set_position(position); self.refresh()

    def apply_delay_to(self, srt_text: str) -> str:
        """تطبيق إعدادات التأخير على SRT."""
        return apply_settings_to_srt(srt_text, self.settings)

    def select_track(self, track_id: str) -> Optional[SubtitleTrack]:
        for t in self.tracks:
            if t.id == track_id:
                self.settings.subtitle_path = t.path
                self.refresh(); return t
        return None

    # ------------------------------------------------------------------
    def build_model(self) -> Dict[str, Any]:
        settings = dict(self.settings.to_dict())
        if settings.get("subdl_api_key"):
            settings["subdl_api_key"] = mask_secret(settings["subdl_api_key"])
        return {
            "title": "الترجمة",
            "media_title": self.media_title,
            "settings": settings,
            "player_args": self.settings.to_player_args(),
            "tracks": [_track_row(t) for t in self.tracks],
            "track_count": len(self.tracks),
            "subdl_key_present": bool(self.subdl_key_present),
            "subdl_key_masked": mask_secret(self._loaded_key),
            "subdl_key_status": self.subdl_key_status(),
            "data_dir": self.data_dir,
            "subdl_results": [redact_text(getattr(r, "raw", r)) for r in self.search_results],
            "actions": ["toggle", "language", "delay", "font_size", "color", "position",
                        "select_track", "subdl_search", "subdl_key_reload",
                        "embedded", "external"],
        }

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        try:
            self.model = self.build_model()
            m = self.model
            settings = m["settings"]
            enabled = bool(settings.get("enabled", True))
            _set_component_text(self, "title", "الترجمة" + (
                " — %s" % self.media_title if self.media_title else ""))
            _set_component_text(self, "status", "%s | %s" % (
                "الترجمة مفعّلة" if enabled else "الترجمة معطّلة",
                m["subdl_key_status"]))
            _set_component_text(
                self, "settings",
                "اللغة=%s التأخير=%sms الحجم=%s اللون=%s الموضع=%s" % (
                    settings.get("language", "ar"), settings.get("delay_ms", 0),
                    settings.get("font_size", 28), settings.get("color", "white"),
                    settings.get("position", "bottom"),
                ),
            )
            rows = list(m["tracks"])
            if not rows:
                rows = [{"name": m["subdl_key_status"], "type": "SubDL", "url": ""}]
            self.set_items(rows)
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.refresh", exc)
            return getattr(self, "model", {})

    # --- ActionMap ----------------------------------------------------
    def _session_can_open(self) -> bool:
        return getattr(self, "session", None) is not None and callable(getattr(self.session, "open", None))

    def _session_open(self, screen_cls: Any, *args: Any, **kwargs: Any) -> Any:
        if not self._session_can_open():
            return None
        try:
            return self.session.open(screen_cls, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.session.open", exc, show_message=True, session=self.session)
            return None

    def key_ok(self) -> Any:
        """OK: اختيار مسار الترجمة الحالي/الأول."""
        try:
            if self.tracks:
                current = getattr(self.settings, "subtitle_path", None)
                target = current or self.tracks[0].id
                return self.select_track(str(target)) or self.tracks[0]
            self.show_message("الترجمة", self.subdl_key_status())
            self.refresh()
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_red(self) -> Any:
        """RED: تفعيل/تعطيل الترجمة."""
        try:
            enabled = self.toggle()
            self.show_message("الترجمة", "الترجمة مفعّلة" if enabled else "الترجمة معطّلة")
            self.refresh()
            return enabled
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_red", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_green(self) -> Any:
        """GREEN: إعادة قراءة مفتاح SubDL من ملف subdl_key.txt وتحديث الحالة."""
        try:
            status = self.refresh_subdl_key_status()
            self.show_message("SubDL", status["status"])
            self.refresh()
            return status
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_yellow(self) -> Any:
        """YELLOW: تبديل تفضيل الترجمة المدمجة/الخارجية."""
        try:
            self.settings.prefer_embedded = not getattr(self.settings, "prefer_embedded", False)
            self.show_message("الترجمة", "المفضّلة: %s" % (
                "مدمجة" if self.settings.prefer_embedded else "خارجية"))
            self.refresh()
            return self.settings.prefer_embedded
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_blue(self) -> Any:
        """BLUE: تدوير موضع الترجمة (أسفل/وسط/أعلى)."""
        try:
            current = getattr(getattr(self.settings, "position", None), "value", "bottom")
            index = (_POSITIONS.index(current) + 1) % len(_POSITIONS) \
                if current in _POSITIONS else 0
            self.set_position(_POSITIONS[index])
            self.show_message("الترجمة", "الموضع: %s" % _POSITIONS[index])
            self.refresh()
            return _POSITIONS[index]
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if self._session_can_open():
                try:
                    from .about_screen import AboutScreen
                except ImportError:  # pragma: no cover
                    from ui.about_screen import AboutScreen  # type: ignore
                return self._session_open(AboutScreen)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        """INFO: حالة المفتاح والإعدادات (مقنّعة)."""
        try:
            m = self.build_model()
            text = "%s\nالمسارات=%s\nاللغة=%s\nالتأخير=%sms" % (
                m["subdl_key_status"], m["track_count"],
                m["settings"].get("language"), m["settings"].get("delay_ms"))
            if self.media_title:
                text = "%s\n%s" % (self.media_title, text)
            self.show_message("الترجمة", text)
            self.refresh()
            return text
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
            return None


def _track_row(track: SubtitleTrack) -> Dict[str, Any]:
    try:
        data = track.to_dict()
    except Exception as exc:  # noqa: BLE001
        log_exception("SubtitlesScreen track row", exc)
        data = {"id": track.id, "name": track.name, "path": track.path}
    if data.get("url"):
        data["url"] = redact_text(data["url"])
    return data


__all__ = ["SubtitlesScreen"]
