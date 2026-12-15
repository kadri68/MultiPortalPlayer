# -*- coding: utf-8 -*-
"""قائمة منسدلة لإجراءات الحساب/القناة (ضغط مطوّل أو زر 9)."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from .base_screen import SafeScreen, _set_component_text
except ImportError:  # pragma: no cover
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore

SKIN_NAME = "settings_fhd.xml"


class ContextMenuScreen(SafeScreen):
    """قائمة إجراءات؛ OK يختار ويرجع بالمفتاح عبر callback الإغلاق."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, title: str = "",
                 actions: Optional[List[Tuple[str, str]]] = None,
                 on_choice: Optional[Callable[[str], Any]] = None,
                 data_dir: Any = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title=title or "إجراءات", **kwargs)
        # بلا data_dir تُقرأ اللغة الافتراضية الإنجليزية فتظهر
        # القائمة غير مترجمة؛ مرّر مجلد البيانات الحقيقي دائماً.
        if data_dir:
            self.data_dir = data_dir
        else:
            try:
                from ..storage import get_writable_data_dir
            except ImportError:
                from storage import get_writable_data_dir  # type: ignore
            self.data_dir = get_writable_data_dir()
        self.menu_title = title
        self.menu_actions = list(actions or [])
        self.on_choice = on_choice
        self.choice: Optional[str] = None
        self.set_title(title or "إجراءات")
        self.refresh()

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        self.model = {"title": self.menu_title,
                      "actions": [a[0] for a in self.menu_actions]}
        self.set_items([{"name": label, "type": "Action", "key": key}
                        for key, label in self.menu_actions])
        _set_component_text(self, "title", self.menu_title)
        return self.model

    def key_ok(self) -> Any:
        index = max(0, min(self.selected_index, len(self.menu_actions) - 1)) \
            if self.menu_actions else -1
        self.choice = self.menu_actions[index][0] if index >= 0 else None
        callback, choice = self.on_choice, self.choice
        self.close()
        if callback is not None and choice:
            return callback(choice)
        return choice


__all__ = ["ContextMenuScreen"]
