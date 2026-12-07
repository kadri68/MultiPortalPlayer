# -*- coding: utf-8 -*-
"""
قائمة/شاشة التحكم بالترجمة (ui.subtitles_screen) — FHD.

- البحث عبر **SubDL**.
- اختيار مسار ترجمة **مدمجة** أو **خارجية**.
- ضبط التأخير/الحجم/اللون/الموضع + تفعيل/تعطيل.
آمن بلا `enigma`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from ..player.subtitles import (EmbeddedSubtitle, SubtitleSettings, SubtitleTrack,
                                    SubDLClient, SubtitleSource, SubtitleSettingsStore, apply_settings_to_srt)
    from .base_screen import SafeScreen, _set_component_text
    from .crash_logger import log_exception
except ImportError:  # pragma: no cover
    from player.subtitles import (EmbeddedSubtitle, SubtitleSettings, SubtitleTrack,  # type: ignore
                                  SubDLClient, SubtitleSource, SubtitleSettingsStore, apply_settings_to_srt)
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore
    from ui.crash_logger import log_exception  # type: ignore

SKIN_NAME = "subtitles_fhd.xml"


class SubtitlesScreen(SafeScreen):
    """شاشة الترجمة."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, *, settings: Optional[SubtitleSettings] = None,
                 tracks: Optional[List[SubtitleTrack]] = None, subdl: Optional[SubDLClient] = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title="الترجمة", **kwargs)
        self.settings = settings or SubtitleSettings()
        self.tracks: List[SubtitleTrack] = list(tracks or [])
        self.subdl = subdl
        self.subtitle_settings_store = None
        self.search_results: List[Any] = []
        self.set_title("الترجمة")
        self.refresh()

    # ------------------------------------------------------------------
    def set_tracks(self, tracks: List[SubtitleTrack]) -> None:
        self.tracks = list(tracks)
        self.refresh()

    def set_embedded(self, embedded: List[EmbeddedSubtitle]) -> None:
        from ..player.subtitles import collect_tracks  # type: ignore
        self.tracks = collect_tracks(embedded=embedded, extra_tracks=self.tracks)
        self.refresh()

    # ------------------------------------------------------------------
    # SubDL
    # ------------------------------------------------------------------
    def search_subdl(self, title: str, *, language: Optional[str] = None, year=None,
                     season_number=None, episode_number=None, type: Optional[str] = None) -> List[Any]:  # noqa: A002
        if not self.subdl:
            return []
        self.search_results = self.subdl.search_subtitles(
            title=title, language=language or self.settings.language, year=year,
            season_number=season_number, episode_number=episode_number, type=type)
        return self.search_results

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

    # SubDL key + store
    def make_subdl(self, **kwargs: Any) -> SubDLClient:
        """إنشاء عميل SubDL من الإعدادات (مفتاح افتراضي + تجاوز)."""
        return SubDLClient.from_settings(self.settings, **kwargs)

    def set_subdl_api_key(self, api_key) -> None:
        self.settings.subdl_api_key = api_key or None
        if self.subtitle_settings_store:
            self.subtitle_settings_store.set_subdl_api_key(api_key)

    def make_subdl_and_search(self, title: str, **kwargs: Any) -> List[Any]:
        client = self.subdl or self.make_subdl()
        return client.search_subtitles(title=title, language=self.settings.subdl_language or self.settings.language, **kwargs)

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
        return {
            "title": "الترجمة",
            "settings": self.settings.to_dict(),
            "player_args": self.settings.to_player_args(),
            "tracks": [t.to_dict() for t in self.tracks],
            "track_count": len(self.tracks),
            "subdl_results": [getattr(r, "raw", r) for r in self.search_results],
            "actions": ["toggle", "language", "delay", "font_size", "color", "position",
                        "select_track", "subdl_search", "embedded", "external"],
        }

    def refresh(self) -> Dict[str, Any]:
        try:
            self.model = self.build_model()
            m = self.model
            settings = m["settings"]
            enabled = bool(settings.get("enabled", True))
            _set_component_text(self, "status", "الترجمة مفعّلة" if enabled else "الترجمة معطّلة")
            _set_component_text(
                self, "settings",
                "اللغة=%s التأخير=%sms الحجم=%s اللون=%s الموضع=%s" % (
                    settings.get("language", "ar"), settings.get("delay_ms", 0),
                    settings.get("font_size", 28), settings.get("color", "white"),
                    settings.get("position", "bottom"),
                ),
            )
            self.set_items(m["tracks"])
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

    def _show_message(self, text: str, msg_type: Optional[int] = None) -> None:
        if not self._session_can_open():
            return
        try:
            from Screens.MessageBox import MessageBox
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.MessageBox import", exc)
            return
        try:
            session = self.session
            session.open(MessageBox, text[:1800], getattr(MessageBox, "TYPE_INFO", 1) if msg_type is None else msg_type)
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.MessageBox open", exc)

    def key_ok(self) -> Any:
        try:
            if self.tracks:
                # OK يختار أول مسار إن لم يكن هناك مسار حالي
                current = getattr(self.settings, "subtitle_path", None)
                target = current or self.tracks[0].id
                return self.select_track(str(target)) or self.tracks[0]
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_red(self) -> Any:
        try:
            return self.toggle()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_red", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_green(self) -> Any:
        try:
            if self._session_can_open():
                self._show_message("GREEN: بحث SubDL\nأدخل العنوان من واجهة البحث؛ لا عملية شبكة على خيط الواجهة")
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_yellow(self) -> Any:
        try:
            if self._session_can_open():
                self._show_message("YELLOW: ترجمة مدمجة / خارجية")
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_blue(self) -> Any:
        try:
            if self._session_can_open():
                self._show_message("BLUE\nاللون/الموضع +/-؛ BLUE لتغيير الموضع")
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if self._session_can_open():
                try:
                    from .about_screen import AboutScreen
                except ImportError:
                    from ui.about_screen import AboutScreen  # type: ignore
                return self._session_open(AboutScreen)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        try:
            if self._session_can_open():
                m = self.build_model()
                self._show_message("الترجمة\nالمسارات=%s\nاللغة=%s\nالتأخير=%sms" % (
                    m["track_count"], m["settings"].get("language"), m["settings"].get("delay_ms")))
                return None
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("SubtitlesScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
            return None

__all__ = ["SubtitlesScreen"]
