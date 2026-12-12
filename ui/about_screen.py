# -*- coding: utf-8 -*-
"""
شاشة "معلومات المطور" (ui.about_screen) — FHD، آمنة بلا enigma.

تعرض بيانات المطور، وتعرض **رقم الهاتف باتجاه LTR** كي لا ينعكس في الواجهة العربية RTL.
"""
from __future__ import annotations

from typing import Any, Dict

try:
    from ..developer import (DEVELOPER_EMAIL, DEVELOPER_FULL, DEVELOPER_NAME,
                             DEVELOPER_PHONE, DEVELOPER_REGION, DEVELOPER_SCHOOL,
                             DEVELOPER_TITLE, developer_info, phone_ltr, phone_tel_uri)
    from .base_screen import SafeScreen, _set_component_text
except ImportError:  # pragma: no cover
    from developer import (DEVELOPER_EMAIL, DEVELOPER_FULL, DEVELOPER_NAME,  # type: ignore
                           DEVELOPER_PHONE, DEVELOPER_REGION, DEVELOPER_SCHOOL,
                           DEVELOPER_TITLE, developer_info, phone_ltr, phone_tel_uri)
    from ui.base_screen import SafeScreen, _set_component_text  # type: ignore

SKIN_NAME = "about_fhd.xml"


class AboutScreen(SafeScreen):
    """شاشة معلومات المطور."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, **kwargs: Any) -> None:
        super().__init__(session, title="معلومات المطور", **kwargs)
        self.info = developer_info()
        self.set_title("معلومات المطور")
        self.refresh()

    def build_model(self) -> Dict[str, Any]:
        return {
            "title": "معلومات المطور",
            "name": DEVELOPER_NAME,
            "full_name": DEVELOPER_FULL,
            "title_role": DEVELOPER_TITLE,
            "school": DEVELOPER_SCHOOL,
            "region": DEVELOPER_REGION,
            "email": DEVELOPER_EMAIL,
            "phone": DEVELOPER_PHONE,
            "phone_ltr": phone_ltr(DEVELOPER_PHONE),   # LTR isolate
            "phone_display": phone_ltr(DEVELOPER_PHONE),
            "phone_tel": phone_tel_uri(DEVELOPER_PHONE),
        }

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        try:
            self.model = self.build_model()
            m = self.model
            _set_component_text(self, "name", m["full_name"])
            _set_component_text(self, "role", m["title_role"])
            _set_component_text(self, "school", m["school"])
            _set_component_text(self, "region", m["region"])
            _set_component_text(self, "email", m["email"])
            _set_component_text(self, "phone", m["phone_ltr"])   # LTR isolate
            return self.model
        except Exception as exc:  # noqa: BLE001
            # CrashLogger إن توفر في base_screen.log_exception؛ لا نسقط enigma2
            try:
                from .crash_logger import log_exception
                log_exception("AboutScreen.refresh", exc)
            except Exception:  # noqa: BLE001
                # fallback print only؛ لا `pass`
                print("AboutScreen.refresh error: %s" % exc)
            return getattr(self, "model", {})

    def as_text(self) -> str:
        """نص عربي RTL مع الهاتف LTR."""
        m = self.model
        return (
            "معلومات المطور\n"
            "الاسم: %s\n" % m["full_name"] +
            "البريد الإلكتروني: %s\n" % m["email"] +
            "الهاتف: %s\n" % m["phone_ltr"]
        )


__all__ = ["AboutScreen"]
