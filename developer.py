# -*- coding: utf-8 -*-
"""
بيانات المطور (Developer Info).

يُعرض رقم الهاتف باتجاه **LTR** حتى لا ينعكس في الواجهة العربية RTL.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict

# ---------------------------------------------------------------------------
# ثوابت
# ---------------------------------------------------------------------------
DEVELOPER_NAME = "الأستاذ محمد قادري"
DEVELOPER_TITLE = "الأستاذ محمد قادري — أستاذ مادة الفيزياء"
DEVELOPER_ROLE = "أستاذ مادة الفيزياء"
DEVELOPER_SCHOOL = "ثانوية محمد الأخضر فيلالي"
DEVELOPER_REGION = "ولاية غرداية - الجزائر"
DEVELOPER_FULL = "الأستاذ محمد قادري — أستاذ مادة الفيزياء، ثانوية محمد الأخضر فيلالي، ولاية غرداية - الجزائر"
DEVELOPER_EMAIL = "kadri68@gmail.com"
DEVELOPER_PHONE = "0662692987"

# مؤشرات Unicode للاتجاه (تمنع عكس الرقم في السياق العربي RTL)
LTR_ISOLATE = "\u2066"      # Left-to-Right Isolate (LRI)
POP_DIRECTIONAL_ISOLATE = "\u2069"  # Pop Directional Isolate (PDI)
LTR_MARK = "\u200e"         # Left-to-Right Mark (LRM)

# نسخة للعرض LTR
DEVELOPER_PHONE_LTR = LTR_ISOLATE + DEVELOPER_PHONE + POP_DIRECTIONAL_ISOLATE


def phone_ltr(phone: str = DEVELOPER_PHONE) -> str:
    """رقم الهاتف معزول بـ LTR (`\\u2066...\\u2069`) كي لا ينعكس في RTL."""
    return LTR_ISOLATE + phone + POP_DIRECTIONAL_ISOLATE


def phone_plain(phone: str = DEVELOPER_PHONE) -> str:
    """رقم الهاتف كما هو (للنسخ/`tel:`)."""
    return phone


def phone_tel_uri(phone: str = DEVELOPER_PHONE) -> str:
    return "tel:" + phone


@dataclass
class DeveloperInfo:
    name: str = DEVELOPER_NAME
    title: str = DEVELOPER_TITLE
    role: str = DEVELOPER_ROLE
    school: str = DEVELOPER_SCHOOL
    region: str = DEVELOPER_REGION
    full_name: str = DEVELOPER_FULL
    email: str = DEVELOPER_EMAIL
    phone: str = DEVELOPER_PHONE
    phone_ltr: str = DEVELOPER_PHONE_LTR

    def to_dict(self) -> Dict[str, str]:
        return asdict(self)


def developer_info() -> Dict[str, str]:
    """بيانات المطور كقاموس."""
    return DeveloperInfo().to_dict()


__all__ = [
    "DeveloperInfo", "developer_info", "phone_ltr", "phone_plain", "phone_tel_uri",
    "DEVELOPER_NAME", "DEVELOPER_TITLE", "DEVELOPER_ROLE", "DEVELOPER_SCHOOL",
    "DEVELOPER_REGION", "DEVELOPER_FULL", "DEVELOPER_EMAIL", "DEVELOPER_PHONE",
    "DEVELOPER_PHONE_LTR", "LTR_ISOLATE", "POP_DIRECTIONAL_ISOLATE", "LTR_MARK",
]
