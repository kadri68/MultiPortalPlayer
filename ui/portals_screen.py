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
    from .base_screen import SafeScreen
    from .crash_logger import log_exception
except ImportError:  # pragma: no cover
    from models import Source  # type: ignore
    from config_loader import load_all_sources, load_sources  # type: ignore
    from storage import Storage, get_writable_data_dir  # type: ignore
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
        self.sources: List[Source] = list(sources or [])
        if not self.sources and sources_dir:
            self.load_sources()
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
