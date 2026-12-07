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
        if not xml:
            return

        cleaned = _clean_skin_xml(xml)
        if not cleaned:
            return

        class_name = self.__class__.__name__
        # اسم فريد لتجنّب تغلّب شاشة موجودة في `domScreens` على skin المضمّن
        skin_name = "MultiPortalPlayer_" + class_name
        try:
            self.skinName = skin_name  # type: ignore[attr-defined]
            self.skin = cleaned  # type: ignore[attr-defined]
            self.skin_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd") + os.sep  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return
        _ensure_components(self, cleaned)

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
        rendered = [_item_text(item) for item in self.items]
        if ENIGMA2_AVAILABLE:
            try:
                lst = self["list"]  # type: ignore[index]
            except Exception:  # noqa: BLE001
                lst = None
            if lst is not None:
                if hasattr(lst, "setList"):
                    _try(lst.setList, rendered)
                else:  # توافق مباشر خارج MenuList
                    _try(setattr, lst, "list", rendered)
                    _try(lst.invalidate)
                _try(lst.invalidate)


def _clean_skin_xml(xml: str) -> str:
    """Enigma2 `fromstring` يرفض Unicode مع `<?xml encoding=...?>`؛ أزل التصريح فقط."""
    text = (xml or "").strip()
    if text.startswith("<?xml"):
        end = text.find("?>")
        if end != -1:
            text = text[end + 2 :].lstrip()
    return text


def _item_text(item: Any) -> str:
    """تحويل عنصر نموذج إلى سطر نصي مضمون لـ MenuList."""
    if item is None:
        return ""
    if isinstance(item, str):
        return item
    if isinstance(item, (tuple, list)):
        return " - ".join(_item_text(x) for x in item if x not in (None, ""))
    if isinstance(item, dict):
        name = item.get("name") or item.get("title") or item.get("label") or item.get("url") or ""
        kind = item.get("kind") or item.get("type") or item.get("source_type") or ""
        extra = item.get("url") or item.get("category") or item.get("group") or ""
        parts = [str(x) for x in (name, kind, extra) if x not in (None, "")]
        return " - ".join(parts) if parts else str(item)
    return str(item)


def _ensure_components(screen: Any, xml: str) -> None:
    """إنشاء components المطلوبة قبل `readSkin` حتى لا تظهر SkinError صامتة."""
    try:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(xml)
    except Exception:  # noqa: BLE001
        return

    for widget in root.findall("widget"):
        name = widget.attrib.get("name")
        if not name or widget.attrib.get("source"):
            continue
        try:
            if name in screen:
                continue
        except Exception:  # noqa: BLE001
            pass

        component = None
        if name == "list":
            try:
                from Components.MenuList import MenuList

                component = MenuList([])
            except Exception:  # noqa: BLE001
                component = None
        elif name == "cover":
            try:
                from Components.Pixmap import Pixmap

                component = Pixmap()
            except Exception:  # noqa: BLE001
                component = None
        if component is None:
            try:
                from Components.Label import Label

                component = Label("")
            except Exception:  # noqa: BLE001
                component = None
        if component is not None:
            _try(screen.__setitem__, name, component)

    def refresh(self) -> None:  # pragma: no cover - يُعاد تعريفه
        pass


__all__ = ["SafeScreen", "ENIGMA2_AVAILABLE"]
