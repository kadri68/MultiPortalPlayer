# -*- coding: utf-8 -*-
"""
شاشة البوابات والمصادر (ui.portals_screen) — FHD.

تعرض المصادر (Stalker/Xtream/M3U)، المفضلة، ويفتح البحث المتقدم / الإعدادات.
منطق البيانات منفصل وآمن بلا `enigma`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from ..models import Source
    from ..config_loader import load_all_sources, load_sources
    from ..storage import Storage
    from .base_screen import SafeScreen
except ImportError:  # pragma: no cover
    from models import Source  # type: ignore
    from config_loader import load_all_sources, load_sources  # type: ignore
    from storage import Storage  # type: ignore
    from ui.base_screen import SafeScreen  # type: ignore

SKIN_NAME = "portal_fhd.xml"


class PortalScreen(SafeScreen):
    """شاشة البوابات والمصادر."""

    skin_name = SKIN_NAME
    title_text = "MultiPortalPlayer"

    def __init__(self, session: Any = None, *, sources_dir: Optional[str] = None,
                 storage: Optional[Storage] = None, sources: Optional[List[Source]] = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title="MultiPortalPlayer", **kwargs)
        self.storage = storage
        self.sources_dir = sources_dir
        self.sources: List[Source] = list(sources or [])
        self.set_title("MultiPortalPlayer")
        self.refresh()

    # ------------------------------------------------------------------
    def load_sources(self) -> List[Source]:
        if self.sources_dir:
            try:
                self.sources = load_all_sources(self.sources_dir)
            except Exception:  # noqa: BLE001
                self.sources = []
        return self.sources

    def set_sources(self, sources: List[Source]) -> None:
        self.sources = list(sources)

    # ------------------------------------------------------------------
    def build_model(self) -> Dict[str, Any]:
        """نموذج بيانات الشاشة (بوابات + مفضلة + إجراءات)."""
        favorites = self.storage.list_favorites(kind="portal") if self.storage else []
        return {
            "title": "MultiPortalPlayer",
            "sources": [s.to_dict() for s in self.sources],
            "source_count": len(self.sources),
            "favorites": [f.to_dict() for f in favorites],
            "actions": ["open", "favorites", "search", "settings", "add_source"],
        }

    def refresh(self) -> Dict[str, Any]:
        self.model = self.build_model()
        self.set_items([_source_row(s) for s in self.sources])
        return self.model

    # ------------------------------------------------------------------
    def toggle_portal_favorite(self, source: Source) -> bool:
        if not self.storage:
            return False
        from ..models import Favorite, FavoriteKind  # type: ignore
        fav = Favorite(id="", key="portal|%s" % source.id, kind=FavoriteKind.PORTAL, name=source.name,
                       source_id=source.id, source_name=source.name, url=source.url)
        return self.storage.toggle_favorite(fav)


def _source_row(s: Source) -> Dict[str, Any]:
    type_label = {"stalker": "Stalker", "xtream": "Xtream", "m3u": "M3U"}.get(
        s.type.value if hasattr(s.type, "value") else str(s.type), "Unknown")
    return {"name": s.name, "type": type_label, "url": s.url, "enabled": s.enabled, "id": s.id}


__all__ = ["PortalScreen"]
