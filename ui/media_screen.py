# -*- coding: utf-8 -*-
"""
شاشة القنوات/الأفلام/المسلسلات (ui.media_screen) — FHD.

تعرض العناصر، بحث/فرز، وخيار **استئناف المشاهدة** أو **البدء من البداية**
(`ResumeManager`)، وتمرير للمشغل (`player.stream_url`). آمن بلا `enigma`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

try:
    from ..providers.media import MediaItem, MediaKind
    from ..player.resume import ResumeManager, key_for_media_item
    from ..player.stream_url import PlayerMode, resolve_player_url
    from .base_screen import SafeScreen
except ImportError:  # pragma: no cover
    from providers.media import MediaItem, MediaKind  # type: ignore
    from player.resume import ResumeManager, key_for_media_item  # type: ignore
    from player.stream_url import PlayerMode, resolve_player_url  # type: ignore
    from ui.base_screen import SafeScreen  # type: ignore

SKIN_NAME = "media_fhd.xml"

_TAB_LIVE = "live"
_TAB_MOVIES = "movies"
_TAB_SERIES = "series"


class MediaScreen(SafeScreen):
    """شاشة محتوى."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, *, items: Optional[List[MediaItem]] = None,
                 resume_manager: Optional[ResumeManager] = None, title: str = "MultiPortalPlayer",
                 player_mode: Union[str, PlayerMode] = PlayerMode.AUTO, **kwargs: Any) -> None:
        super().__init__(session, title=title, **kwargs)
        self.all_items: List[MediaItem] = list(items or [])
        self.resume_manager = resume_manager
        self.player_mode = PlayerMode.from_value(player_mode)
        self.active_tab = _TAB_LIVE
        self.filter_text = ""
        self.sort_by = "name"
        self.set_title(title)
        self.refresh()

    # ------------------------------------------------------------------
    def set_items_source(self, items: List[MediaItem]) -> None:
        self.all_items = list(items)
        self.refresh()

    def set_tab(self, tab: str) -> None:
        self.active_tab = tab
        self.refresh()

    def set_filter(self, text: str) -> None:
        self.filter_text = text or ""
        self.refresh()

    def set_sort(self, sort_by: str) -> None:
        self.sort_by = sort_by or "name"
        self.refresh()

    # ------------------------------------------------------------------
    def visible_items(self) -> List[MediaItem]:
        kinds = {
            _TAB_LIVE: (MediaKind.LIVE, MediaKind.RADIO),
            _TAB_MOVIES: (MediaKind.MOVIE,),
            _TAB_SERIES: (MediaKind.SERIES, MediaKind.EPISODE),
        }.get(self.active_tab)
        items = self.all_items
        if kinds is not None:
            items = [i for i in items if i.kind in kinds]
        if self.filter_text:
            needle = self.filter_text.lower()
            items = [i for i in items if needle in (i.name or "").lower()]
        return self._sorted(items)

    def _sorted(self, items: List[MediaItem]) -> List[MediaItem]:
        key = self.sort_by
        if key == "rating":
            return sorted(items, key=lambda i: (i.rating or 0.0), reverse=True)
        if key == "year":
            return sorted(items, key=lambda i: (i.year or ""), reverse=True)
        if key == "number":
            return sorted(items, key=lambda i: (i.number or 0))
        return sorted(items, key=lambda i: (i.name or "").lower())

    # ------------------------------------------------------------------
    def build_model(self) -> Dict[str, Any]:
        vis = self.visible_items()
        return {
            "title": self.title_text,
            "active_tab": self.active_tab,
            "tabs": [_TAB_LIVE, _TAB_MOVIES, _TAB_SERIES],
            "count": len(vis),
            "items": [self._row(i) for i in vis],
            "filter": self.filter_text,
            "sort_by": self.sort_by,
        }

    def _row(self, item: MediaItem) -> Dict[str, Any]:
        key = key_for_media_item(item)
        resume = self.resume_manager.get(key) if self.resume_manager else None
        return {
            "name": item.name, "kind": item.kind.value, "id": item.id, "logo": item.logo,
            "group": item.group or item.category_name, "rating": item.rating, "year": item.year,
            "number": item.number, "stream_url": item.stream_url,
            # خيارات الاستئناف
            "can_resume": bool(self.resume_manager and self.resume_manager.can_resume(key)),
            "resume_position": resume.position_seconds if resume else 0.0,
            "progress_percent": resume.progress_percent if resume else None,
        }

    def refresh(self) -> Dict[str, Any]:
        self.model = self.build_model()
        self.set_items(self.model["items"])
        return self.model

    # ------------------------------------------------------------------
    # التشغيل
    # ------------------------------------------------------------------
    def playback_for(self, item: MediaItem, *, restart: bool = False, provider: Any = None):
        """بناء `StreamPlayback`؛ مع `restart` يُبدأ من البداية، وإلا يُستأنف."""
        pb = resolve_player_url(item, provider=provider, mode=self.player_mode)
        key = key_for_media_item(item)
        if not restart and self.resume_manager and self.resume_manager.can_resume(key):
            pb.extra["start_position_seconds"] = self.resume_manager.resume_position(key) or 0.0
        else:
            pb.extra["start_position_seconds"] = 0.0
        pb.extra["resume_mode"] = "restart" if restart else "resume"
        return pb

    def resume_options(self, item: MediaItem) -> Dict[str, Any]:
        """خيارات واضحة: `resume` من آخر نقطة أو `restart` من البداية."""
        key = key_for_media_item(item)
        if self.resume_manager:
            return self.resume_manager.choice(key).to_dict()
        return {"key": key, "has_resume": False, "mode": "restart"}


__all__ = ["MediaScreen"]
