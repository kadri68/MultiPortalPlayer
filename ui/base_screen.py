# -*- coding: utf-8 -*-
"""
شاشة أساس آمنة (ui.base_screen).

ترث من `Screens.Screen.Screen` عند توفر Enigma2، وإلا تستخدم `object`،
ولا تُكسر أثناء الاختبار خارج Enigma2. منطق البيانات منفصل (`model`).
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# توافق Enigma2
# ---------------------------------------------------------------------------
ENIGMA2_AVAILABLE = False
try:  # Enigma2
    from Screens.Screen import Screen  # type: ignore
    ENIGMA2_AVAILABLE = True
except Exception:  # noqa: BLE001
    Screen = object  # type: ignore


def _try(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception:  # noqa: BLE001
        return None


class SafeScreen(Screen):  # type: ignore[misc,valid-type]
    """شاشة Enigma2 آمنة؛ تعمل كـ object خارج Enigma2."""

    skin_xml: Optional[str] = None
    skin_name: Optional[str] = None

    def __init__(self, session: Any = None, *args: Any, **kwargs: Any) -> None:
        self.session = session
        self.title_text = kwargs.pop("title", "")
        self.items: List[Any] = []
        self.model: Dict[str, Any] = {}
        self._enigma = ENIGMA2_AVAILABLE and session is not None
        if ENIGMA2_AVAILABLE:
            try:
                super().__init__(session)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001
                self._enigma = False
        self._apply_skin()

    # ------------------------------------------------------------------
    def _apply_skin(self) -> None:
        if not ENIGMA2_AVAILABLE:
            return
        xml = self.load_skin_xml()
        if xml:
            try:
                self.skinName = self.skin_name or self.__class__.__name__  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
            # محاولة ضبط skin مباشرة إن أمكن
            _try(setattr, self, "skin", xml)

    def load_skin_xml(self) -> Optional[str]:
        """قراءة ملف XML الخاص بالشاشة إن وُجد."""
        if self.skin_xml:
            return self.skin_xml
        name = self.skin_name
        if not name:
            return None
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd", name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return None

    # ------------------------------------------------------------------
    def set_title(self, title: str) -> None:
        self.title_text = title
        if ENIGMA2_AVAILABLE:
            _try(self.setTitle, title)  # type: ignore[attr-defined]

    def set_items(self, items: List[Any]) -> None:
        self.items = list(items)
        if ENIGMA2_AVAILABLE:
            lst = self.__dict__.get("list")
            if lst is not None:
                _try(setattr, lst, "list", self.items)
                _try(lst.invalidate)
            _try(self["list"].setList, self.items)  # type: ignore[index]

    def refresh(self) -> None:  # pragma: no cover - يُعاد تعريفه
        pass


__all__ = ["SafeScreen", "ENIGMA2_AVAILABLE"]
