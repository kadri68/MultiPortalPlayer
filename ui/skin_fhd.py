# -*- coding: utf-8 -*-
"""تحميل وتعريف واجهات FHD (1920x1080) لـ Enigma2."""
from __future__ import annotations

import os
from typing import Optional

_SKIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd")

# دقة FHD
FHD_WIDTH = 1920
FHD_HEIGHT = 1080

# ألوان أنيقة (ARGB)
COLOR_BG = "#1A1A2E"
COLOR_PANEL = "#16213E"
COLOR_ACCENT = "#0F3460"
COLOR_HIGHLIGHT = "#E94560"
COLOR_TEXT = "#EAEAEA"
COLOR_MUTED = "#A0A0B0"


def skin_path(name: str) -> str:
    return os.path.join(_SKIN_DIR, name)


def load_skin_xml(name: str) -> Optional[str]:
    """قراءة ملف XML للواجهة؛ None إن غاب."""
    try:
        with open(skin_path(name), "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def list_skins() -> list:
    try:
        return sorted(f for f in os.listdir(_SKIN_DIR) if f.lower().endswith(".xml"))
    except OSError:
        return []


__all__ = ["FHD_WIDTH", "FHD_HEIGHT", "skin_path", "load_skin_xml", "list_skins",
           "COLOR_BG", "COLOR_PANEL", "COLOR_ACCENT", "COLOR_HIGHLIGHT", "COLOR_TEXT", "COLOR_MUTED"]
