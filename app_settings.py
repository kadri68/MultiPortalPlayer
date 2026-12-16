# -*- coding: utf-8 -*-
"""إعدادات التطبيق: سمة لونية، لغة، حجم صفحة — محفوظة على الجهاز."""
from __future__ import annotations

import json
import os
from typing import Any, Dict

THEMES: Dict[str, Dict[str, str]] = {
    "midnight": {"name_ar": "أزرق ليلي", "name_en": "Midnight Blue",
                 "bg": "#10101E", "panel": "#16213E", "accent": "#E94560",
                 "text": "#FFFFFF", "muted": "#A0A0B0", "warn": "#FFC857"},
    "emerald": {"name_ar": "زمردي", "name_en": "Emerald",
                "bg": "#0B1F17", "panel": "#123528", "accent": "#2ECC71",
                "text": "#FFFFFF", "muted": "#9FC5B2", "warn": "#FFC857"},
    "violet": {"name_ar": "بنفسجي", "name_en": "Violet",
               "bg": "#1B1030", "panel": "#2A1A4A", "accent": "#9B59F0",
               "text": "#FFFFFF", "muted": "#B8A6D9", "warn": "#FFC857"},
    "gold": {"name_ar": "أسود ذهبي", "name_en": "Black & Gold",
             "bg": "#0D0D0D", "panel": "#1F1A0E", "accent": "#D4AF37",
             "text": "#FFFFFF", "muted": "#B8AE94", "warn": "#FF8C42"},
    "ocean": {"name_ar": "محيطي", "name_en": "Ocean",
              "bg": "#06222E", "panel": "#0B3547", "accent": "#17BEBB",
              "text": "#FFFFFF", "muted": "#93BCC7", "warn": "#FFC857"},
}

STRINGS = {
    "category": {"ar": "التصنيف", "en": "Category"},
    "all": {"ar": "الكل", "en": "All"},
    "live": {"ar": "مباشر", "en": "Live"},
    "movies": {"ar": "أفلام", "en": "Movies"},
    "series": {"ar": "مسلسلات", "en": "Series"},
    "loading": {"ar": "جارٍ التحميل…", "en": "Loading…"},
    "from_cache": {"ar": "من الذاكرة الداخلية", "en": "From internal cache"},
    "last_update": {"ar": "آخر تحديث", "en": "Last update"},
    "press0": {"ar": "اضغط 0 للتحديث", "en": "Press 0 to refresh"},
    "expires": {"ar": "ينتهي", "en": "Expires"},
    "expired": {"ar": "منتهي", "en": "Expired"},
    "days_left": {"ar": "باقي %d يوم", "en": "%d days left"},
    "unknown_expiry": {"ar": "الصلاحية غير معروفة", "en": "Expiry unknown"},
    "settings": {"ar": "الإعدادات", "en": "Settings"},
    "theme": {"ar": "السمة اللونية", "en": "Color theme"},
    "language": {"ar": "اللغة", "en": "Language"},
    "page_size": {"ar": "عدد الصفوف في الصفحة", "en": "Rows per page"},
    "checking": {"ar": "جارٍ فحص الحسابات…", "en": "Checking accounts…"},
}

DEFAULTS = {"theme": "midnight", "language": "en", "page_size": 8, "rows_accounts": 8, "rows_channels": 8, "rows_groups": 8, "rows_settings": 12, "pin": "", "font_size": 40, "font_name": "Regular", "show_in_main_menu": True, "preview": False, "adult": False, "player": "auto", "mag_profile": "auto", "sub_size": "medium", "sub_color": "white", "sub_bg": "black", "sub_pos": 0, "sub_lang": "ar", "sub_delay_ms": 0}
_cache: Dict[str, Any] = {}


def settings_path(data_dir: str) -> str:
    return os.path.join(data_dir, "app_settings.json")


def load_settings(data_dir: str) -> Dict[str, Any]:
    if _cache.get("dir") == data_dir and "data" in _cache:
        return dict(_cache["data"])
    data = dict(DEFAULTS)
    try:
        with open(settings_path(data_dir), encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
    except Exception:
        pass
    if data.get("theme") not in THEMES:
        data["theme"] = "midnight"
    if data.get("language") not in ("ar", "en", "fr"):
        data["language"] = "en"
    for _key, _default, _lo, _hi in (
            ("page_size", 8, 4, 16), ("rows_accounts", 8, 4, 16),
            ("rows_channels", 8, 4, 16), ("rows_groups", 8, 4, 16),
            ("rows_settings", 12, 8, 20)):
        try:
            data[_key] = max(_lo, min(_hi, int(data.get(_key) or _default)))
        except Exception:
            data[_key] = _default
    if data.get("sub_size") not in ("small", "medium", "large", "xlarge", "huge", "xhuge"):
        data["sub_size"] = "medium"
    if data.get("sub_color") not in ("white", "yellow", "green"):
        data["sub_color"] = "white"
    if data.get("sub_bg") not in ("black", "none"):
        data["sub_bg"] = "black"
    if data.get("sub_lang") not in ("ar", "en", "fr", "es", "tr"):
        data["sub_lang"] = "ar"
    try:
        data["sub_pos"] = max(0, min(4, int(data.get("sub_pos") or 0)))
    except Exception:
        data["sub_pos"] = 0
    try:
        data["sub_delay_ms"] = max(-10000, min(10000, int(data.get("sub_delay_ms") or 0)))
    except Exception:
        data["sub_delay_ms"] = 0
    _cache.update({"dir": data_dir, "data": dict(data)})
    return data


def save_settings(data_dir: str, data: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in (data or {}).items() if k in DEFAULTS})
    os.makedirs(data_dir, exist_ok=True)
    tmp = settings_path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, ensure_ascii=False)
    os.replace(tmp, settings_path(data_dir))
    _cache.update({"dir": data_dir, "data": dict(merged)})
    return merged


def current_theme(data_dir: str) -> Dict[str, str]:
    return THEMES[load_settings(data_dir)["theme"]]


def tr(data_dir: str, key: str) -> str:
    lang = load_settings(data_dir)["language"]
    entry = STRINGS.get(key) or {}
    return entry.get(lang) or entry.get("en") or entry.get("ar") or key


def apply_theme(xml: str, data_dir: str) -> str:
    """استبدال ألوان السمة الافتراضية في XML بألوان السمة المختارة."""
    theme = current_theme(data_dir)
    for old, key in (("#10101E", "bg"), ("#1A1A2E", "bg"),
                     ("#16213E", "panel"), ("#E94560", "accent"),
                     ("#A0A0B0", "muted"), ("#FFC857", "warn")):
        xml = xml.replace(old, theme[key])
    return xml


SUB_CYCLES = {
    "sub_size": ("small", "medium", "large", "xlarge", "huge", "xhuge"),
    "sub_color": ("white", "yellow", "green"),
    "sub_bg": ("black", "none"),
    "sub_lang": ("ar", "en", "fr", "es", "tr"),
}

def cycle_sub_setting(data_dir, key):
    """تدوير إعداد ترجمة وحفظه دائماً؛ يعيد القيمة الجديدة."""
    data = load_settings(data_dir)
    if key == "sub_pos":
        data[key] = (int(data.get(key) or 0) + 1) % 5
    else:
        opts = SUB_CYCLES[key]
        cur = data.get(key)
        data[key] = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else opts[0]
    save_settings(data_dir, data)
    return data[key]


def step_sub_setting(data_dir, key, delta):
    """خطوة واحدة في إعداد ترجمة دون التفاف عند الطرفين؛ يعيد القيمة."""
    data = load_settings(data_dir)
    if key == "sub_pos":
        data[key] = max(0, min(4, int(data.get(key) or 0) + int(delta)))
    else:
        opts = SUB_CYCLES[key]
        cur = data.get(key)
        idx = opts.index(cur) if cur in opts else 0
        data[key] = opts[max(0, min(len(opts) - 1, idx + int(delta)))]
    save_settings(data_dir, data)
    return data[key]
