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
    from .base_screen import SafeScreen
except ImportError:  # pragma: no cover
    from player.subtitles import (EmbeddedSubtitle, SubtitleSettings, SubtitleTrack,  # type: ignore
                                  SubDLClient, SubtitleSource, SubtitleSettingsStore, apply_settings_to_srt)
    from ui.base_screen import SafeScreen  # type: ignore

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
        self.model = self.build_model()
        self.set_items(self.model["tracks"])
        return self.model


__all__ = ["SubtitlesScreen"]
