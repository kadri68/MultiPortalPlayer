# -*- coding: utf-8 -*-
"""لوحة مفاتيح على الشاشة لإعادة التسمية والبحث."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

try:
    from .base_screen import SafeScreen, _set_component_text
except ImportError:  # pragma: no cover
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore

SKIN_NAME = "settings_fhd.xml"
_ROWS = [
    "1234567890",
    "abcdefghijklmnopqrstuvwxyz",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ابتثجحخدذرزسشصضطظعغفقكلمنهوي",
    " -_@.",
]


class KeyboardScreen(SafeScreen):
    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, title: str = "",
                 text: str = "",
                 on_done: Optional[Callable[[str], Any]] = None,
                 **kwargs: Any) -> None:
        super().__init__(session, title=title or "إدخال نص", **kwargs)
        self.keyboard_title = title
        self.text = text or ""
        self.on_done = on_done
        self.set_title(title or "إدخال نص")
        self.refresh()

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        self.model = {"text": self.text}
        rows: List[Dict[str, Any]] = [
            {"name": "النص: %s" % (self.text or "—"), "type": "Info"}]
        for row in _ROWS:
            rows.append({"name": " ".join(row), "type": "Keys", "row": row})
        rows.append({"name": "GREEN: تأكيد   RED: حذف حرف   BLUE: مسافة   EXIT: إلغاء",
                     "type": "Info"})
        self.set_items(rows)
        _set_component_text(self, "title", self.keyboard_title)
        _set_component_text(self, "status", self.text)
        return self.model

    def _current_row(self) -> str:
        index = self.selected_index - 1
        return _ROWS[index] if 0 <= index < len(_ROWS) else ""

    def handle_right(self) -> Any:
        row = self._current_row()
        if row:
            self._char_index = (getattr(self, "_char_index", 0) + 1) % len(row)
            self.status = row[self._char_index]
            _set_component_text(self, "status", "%s  [%s]" % (self.text, row[self._char_index]))
        return self.model

    def handle_left(self) -> Any:
        row = self._current_row()
        if row:
            self._char_index = (getattr(self, "_char_index", 0) - 1) % len(row)
            _set_component_text(self, "status", "%s  [%s]" % (self.text, row[self._char_index]))
        return self.model

    def key_ok(self) -> Any:
        row = self._current_row()
        if row:
            index = min(getattr(self, "_char_index", 0), len(row) - 1)
            self.text += row[index]
            self.refresh()
        return self.model

    def key_red(self) -> Any:
        self.text = self.text[:-1]
        self.refresh()
        return self.model

    def key_blue(self) -> Any:
        self.text += " "
        self.refresh()
        return self.model

    def key_green(self) -> Any:
        callback, text = self.on_done, self.text.strip()
        self.close()
        if callback is not None:
            return callback(text)
        return text


__all__ = ["KeyboardScreen"]
