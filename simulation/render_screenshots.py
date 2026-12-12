# -*- coding: utf-8 -*-
"""
مولّد لقطات شاشة **FHD 1920x1080** للمحاكاة (عربي RTL).

- إن توفّر **Pillow** -> **PNG** (`screenshots/*.png`) مع خط عربي (`NotoNaskhArabic`/`HONORSansVFArabic`)
  و`direction="rtl"` عند توفر raqm؛ وإلا SVG.
- إن غاب Pillow -> **SVG** (`screenshots/*.svg`) عربي RTL صالح (يعرضه GitHub). **لا يكسر.**
- لقطات المشروع الحالي + على GitHub (داخل المستودع + `screenshots/` + README).

هذه لقطات **مولّدة من نموذج الشاشة headless**، وليست التقاطاً من تشغيل Enigma2 حي.
"""
from __future__ import annotations

import html
import os
import re
from typing import Any, Dict, List, Optional, Tuple

W, H = 1920, 1080
BG = "#1A1A2E"; PANEL = "#16213E"; ACCENT = "#0F3460"; HIGH = "#E94560"; TEXT = "#EAEAEA"; MUTED = "#A0A0B0"

FALLBACK_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/roboto/Roboto-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/system/fonts/DroidSans.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/system/fonts/NotoSans-Regular.ttf",
    "/data/data/com.termux/files/usr/share/fonts/DejaVuSans.ttf",
    "DejaVuSans.ttf", "NotoSans-Regular.ttf", "DroidSans.ttf", "Arial",
]

AR_FONT_CANDIDATES = [
    "/system/fonts/NotoNaskhArabic-Regular.ttf",
    "/system/fonts/NotoNaskhArabicUI-Regular.ttf",
    "/system/fonts/HONORSansVFArabic.ttf",
    "/system/fonts/DroidSans.ttf",
    "/system/fonts/NotoSans-Regular.ttf",
    "NotoNaskhArabic-Regular.ttf",
    "Arial",
]

PHONE_LTR = "\u2066" + "0662692987" + "\u2069"


FONT_SEARCH_DIRS = [
    "/system/fonts",
    "/usr/share/fonts", "/usr/local/share/fonts", "/usr/share/fonts/truetype",
    "/data/data/com.termux/files/usr/share/fonts",
    os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
]

_FONT_CMAP_CACHE: Dict[str, Any] = {}


def _find_font_file(name_or_path: str) -> Optional[str]:
    """إيجاد ملف خط بالاسم/المسار في مجلدات النظام."""
    if not name_or_path:
        return None
    if os.path.exists(name_or_path):
        return name_or_path
    base = os.path.basename(name_or_path)
    for d in FONT_SEARCH_DIRS:
        if not os.path.isdir(d):
            continue
        direct = os.path.join(d, base)
        if os.path.exists(direct):
            return direct
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn == base:
                    return os.path.join(root, fn)
    return None


def _find_arabic_font() -> Optional[str]:
    """خط عربي (NotoNaskhArabic/HONORSansVFArabic/DroidSansArabic/NotoSansArabic)."""
    for c in AR_FONT_CANDIDATES:
        found = _find_font_file(c)
        if found:
            return found
    return None


def _find_fallback_font() -> Optional[str]:
    """خط بديل يدعم اللاتينية + الأرقام + الرموز (DejaVuSans/NotoSans/DroidSans/Roboto/Arial)."""
    for c in FALLBACK_FONT_CANDIDATES:
        found = _find_font_file(c)
        if found:
            return found
    return None


def _load_cmap(font_path: Optional[str]):
    if not font_path or not os.path.exists(font_path):
        return {}
    if font_path in _FONT_CMAP_CACHE:
        return _FONT_CMAP_CACHE[font_path]
    cmap: Dict[int, Any] = {}
    try:
        from fontTools.ttLib import TTFont
        cmap = TTFont(font_path).getBestCmap() or {}
    except Exception:  # noqa: BLE001
        cmap = {}
    _FONT_CMAP_CACHE[font_path] = cmap
    return cmap


def _has_glyph(font_path: Optional[str], ch: str) -> bool:
    """هل الخط يحوي glyph للحرف؟ (cmap عبر fontTools)."""
    if not ch:
        return True
    if not font_path or not os.path.exists(font_path):
        return True  # لا نمنع؛ Pillow يحاول
    cmap = _load_cmap(font_path)
    if not cmap:
        return True
    return ord(ch) in cmap


def _pillow_available() -> bool:
    try:
        import PIL  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _raqm_available() -> bool:
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# بناء محتوى اللقطات من نموذج التطبيق
# ---------------------------------------------------------------------------

def _screenshots_from_report(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    screens = report.get("screens", {})
    dev = report.get("developer", {})
    portal = screens.get("portal", {})
    media = screens.get("media", {})
    subs = screens.get("subtitles", {})
    about = screens.get("about", {})

    portal_lines = ["%s  [%s]" % (s.get("name", ""), s.get("type", "")) for s in portal.get("sources", [])[:8]]
    media_lines = ["%s  -  %s" % (i.get("name", ""), i.get("kind", "")) for i in media.get("items", [])[:8]]
    sub_lines = [
        "الترجمة: %s" % ("مفعّلة" if subs.get("settings", {}).get("enabled", True) else "معطّلة"),
        "اللغة: %s" % subs.get("settings", {}).get("language", "ar"),
        "التأخير: %s ms" % subs.get("settings", {}).get("delay_ms", 0),
        "الحجم: %s" % subs.get("settings", {}).get("font_size", 28),
        "اللون: %s" % subs.get("settings", {}).get("color", "white"),
        "الموضع: %s" % subs.get("settings", {}).get("position", "bottom"),
        "مسارات مدمجة/خارجية + SubDL",
    ]

    return [
        {
            "id": "01_portals",
            "title": "MultiPortalPlayer — البوابات والمصادر",
            "subtitle": "Stalker/Ministra + Xtream + M3U - JSON/TXT - FHD",
            "lines": portal_lines or ["لا مصادر"],
            "footer": "OK: فتح   RED: مفضلة   GREEN: بحث   MENU: إعدادات",
        },
        {
            "id": "02_media",
            "title": "القنوات / الأفلام / المسلسلات",
            "subtitle": "مباشر + VOD + مسلسلات - بحث/فرز - استئناف أو بدء من البداية",
            "lines": media_lines or ["لا عناصر"],
            "footer": "OK: تشغيل   RED: استئناف   GREEN: من البداية   BLUE: ترجمة",
            "note": "استئناف: %s" % (report.get("resume_choice", {}) or {}).get("mode", "restart"),
        },
        {
            "id": "03_subtitles",
            "title": "الترجمة الاحترافية",
            "subtitle": "SubDL - مدمجة/خارجية - SRT/VTT/ASS->SRT - تأخير/حجم/لون/موضع",
            "lines": sub_lines,
            "footer": "SubDL key من ملف subdl_key.txt - إعدادات خارجية",
        },
        {
            "id": "04_about",
            "title": "معلومات المطور",
            "subtitle": about.get("full_name") or dev.get("full_name", ""),
            "lines": [
                about.get("school") or dev.get("school", ""),
                about.get("region") or dev.get("region", ""),
                "البريد: %s" % (about.get("email") or dev.get("email", "")),
                "الهاتف: %s" % PHONE_LTR,   # LTR
            ],
            "footer": "MultiPortalPlayer 1.x",
        },
    ]


# ---------------------------------------------------------------------------
# SVG (بدون تبعيات)
# ---------------------------------------------------------------------------

def _svg_escape(s: str) -> str:
    return html.escape(s or "", quote=True)


def _render_svg(shot: Dict[str, Any], path: str) -> None:
    lines = shot.get("lines", [])
    parts: List[str] = []
    parts.append('<?xml version="1.0" encoding="UTF-8"?>')
    parts.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" direction="rtl">' % (W, H, W, H))
    parts.append('<rect width="100%%" height="100%%" fill="%s"/>' % BG)
    # شريط علوي
    parts.append('<rect x="0" y="0" width="%d" height="90" fill="%s"/>' % (W, PANEL))
    parts.append('<text x="1860" y="58" text-anchor="end" font-family="NotoNaskhArabic,Arial" font-size="38" fill="%s">%s</text>'
                 % (TEXT, _svg_escape(shot.get("title", ""))))
    parts.append('<text x="60" y="58" text-anchor="start" font-family="monospace" font-size="30" fill="%s">0662692987</text>' % MUTED)
    # بطاقة
    parts.append('<rect x="60" y="130" width="1800" height="810" rx="18" fill="%s"/>' % PANEL)
    parts.append('<text x="1820" y="200" text-anchor="end" font-family="NotoNaskhArabic,Arial" font-size="30" fill="%s">%s</text>'
                 % (HIGH, _svg_escape(shot.get("subtitle", ""))))
    y = 270
    for ln in lines[:10]:
        # الهاتف LTR
        if "0662692987" in ln:
            parts.append('<text x="1820" y="%d" text-anchor="end" font-family="NotoNaskhArabic,Arial" font-size="32" fill="%s">%s</text>'
                         % (y, TEXT, _svg_escape(ln)))
        else:
            parts.append('<text x="1820" y="%d" text-anchor="end" font-family="NotoNaskhArabic,Arial" font-size="32" fill="%s">%s</text>'
                         % (y, TEXT, _svg_escape(ln)))
        y += 60
    if shot.get("note"):
        parts.append('<text x="1820" y="900" text-anchor="end" font-family="NotoNaskhArabic,Arial" font-size="28" fill="%s">%s</text>'
                     % (MUTED, _svg_escape(shot["note"])))
    # شريط سفلي
    parts.append('<rect x="0" y="990" width="%d" height="90" fill="%s"/>' % (W, ACCENT))
    parts.append('<text x="960" y="1045" text-anchor="middle" font-family="NotoNaskhArabic,Arial" font-size="26" fill="%s">%s</text>'
                 % (TEXT, _svg_escape(shot.get("footer", ""))))
    parts.append('</svg>')
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts))


# ---------------------------------------------------------------------------
# PNG (Pillow)
# ---------------------------------------------------------------------------

def _shaping_available() -> bool:
    try:
        import arabic_reshaper  # noqa: F401
        from bidi.algorithm import get_display  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _prepare_arabic(s: str, rtl_engine: bool) -> str:
    """تشكيل العربية + ترتيب bidi عند غياب محرك raqm."""
    if rtl_engine or not s:
        return s
    if _shaping_available():
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            return get_display(arabic_reshaper.reshape(s))
        except Exception:  # noqa: BLE001
            return s
    return s


# حروف عربية + أشكال العرض (presentation forms) + أرقام عربية
_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF\u0660-\u0669\u06F0-\u06F9]")

_SYMBOL_MAP = {"->": "->", "\u2192": "->", "\u2190": "<-", "\u2194": "<->", "\u2022": "-", "\u2713": "OK", "\u2714": "OK"}


def _sanitize_symbols(s: str) -> str:
    """استبدال رموز قد لا يحويها الخط ببدائل آمنة (منع `.notdef` □)."""
    if not s:
        return s
    out = s
    for k, v in _SYMBOL_MAP.items():
        out = out.replace(k, v)
    return out


def _is_arabic_char(ch: str) -> bool:
    return bool(_ARABIC_RE.match(ch))


def _split_runs(s: str) -> List[Tuple[str, bool]]:
    """تقسيم إلى مقاطع: (نص، is_arabic)."""
    runs: List[Tuple[str, bool]] = []
    cur = ""
    cur_ar: Optional[bool] = None
    for ch in s:
        ar = _is_arabic_char(ch)
        if cur_ar is None or ar == cur_ar:
            cur += ch
            cur_ar = ar
        else:
            runs.append((cur, bool(cur_ar)))
            cur = ch
            cur_ar = ar
    if cur:
        runs.append((cur, bool(cur_ar)))
    return runs


def _draw_fallback(d, s: str, xy: Tuple[int, int], font_ar, font_fb, fill, anchor: str = "ra",
                   font_ar_path: Optional[str] = None, font_fb_path: Optional[str] = None) -> None:
    """
    رسم نص بـ **خط بديل (fallback)**: المقاطع العربية بخط عربي، واللاتينية/الأرقام/الرموز بخط بديل،
    حتى لا تظهر مربعات فارغة (.notdef □). يدعم محاذاة يمين/يسار/وسط.
    """
    s = _sanitize_symbols(s)
    runs = _split_runs(s)

    def _font_for(run_ar: bool, run: str):
        if run_ar:
            return font_ar
        # التأكد أن الخط البديل يحوي المحرف؛ وإلا الخط الأساسي
        return font_fb if font_fb is not None else font_ar

    widths = [d.textlength(run, font=_font_for(is_ar, run)) for run, is_ar in runs]
    total = sum(widths)
    halign = anchor[0] if anchor else "l"
    valign = anchor[1] if len(anchor) > 1 else "a"
    x, y = xy
    if halign == "r":
        cx = x - total
    elif halign in ("m", "c"):
        cx = x - total / 2.0
    else:
        cx = x
    for (run, is_ar), w in zip(runs, widths):
        f = _font_for(is_ar, run)
        d.text((cx, y), run, font=f, fill=fill, anchor="l" + valign)
        cx += w


def _render_png(shot: Dict[str, Any], path: str) -> bool:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # noqa: BLE001
        return False

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    font_path = _find_arabic_font()
    fallback_path = _find_fallback_font() or font_path
    rtl = _raqm_available()

    def font(size: int, path=None):
        try:
            p = path or font_path
            return ImageFont.truetype(p, size) if p else ImageFont.load_default(size=size)
        except Exception:  # noqa: BLE001
            try:
                return ImageFont.truetype(fallback_path, size) if fallback_path else ImageFont.load_default(size=size)
            except Exception:
                return ImageFont.load_default(size=size)

    def text(xy, s, size, fill, anchor="ra", align="right"):
        s = _sanitize_symbols(_prepare_arabic(s, rtl))
        font_ar = font(size)
        font_fb = font(size, path=fallback_path)
        if rtl:
            kw = {"direction": "rtl", "language": "ar", "align": align}
            try:
                d.text(xy, s, font=font_ar, fill=fill, anchor=anchor, **kw)
                return
            except Exception:  # noqa: BLE001
                pass
        # بلا raqm: تقسيم مقاطع + خط بديل
        _draw_fallback(d, s, (int(xy[0]), int(xy[1])), font_ar, font_fb, fill, anchor=anchor,
                       font_ar_path=font_path, font_fb_path=fallback_path)

    # شريط علوي
    d.rectangle([0, 0, W, 90], fill=PANEL)
    text((W - 60, 45), shot.get("title", ""), 38, TEXT, anchor="rm")
    # هاتف LTR على اليسار
    d.text((60, 30), "0662692987", font=font(30), fill=MUTED, anchor="lm")
    # بطاقة
    d.rounded_rectangle([60, 130, 1860, 940], radius=18, fill=PANEL)
    text((W - 120, 195), shot.get("subtitle", ""), 30, HIGH, anchor="rm")
    y = 270
    for ln in shot.get("lines", [])[:10]:
        text((W - 120, y), ln, 32, TEXT, anchor="rm")
        y += 60
    if shot.get("note"):
        text((W - 120, 905), shot["note"], 28, MUTED, anchor="rm")
    # شريط سفلي
    d.rectangle([0, 990, W, H], fill=ACCENT)
    text((W // 2, 1035), shot.get("footer", ""), 26, TEXT, anchor="mm", align="center")

    img.save(path, "PNG")
    return True


# ---------------------------------------------------------------------------
# الواجهة
# ---------------------------------------------------------------------------

def render_screenshots(out_dir: str, report: Optional[Dict[str, Any]] = None,
                       prefer_png: bool = True) -> List[str]:
    """توليد لقطات FHD. يُعاد قائمة مسارات الملفات المكتوبة."""
    os.makedirs(out_dir, exist_ok=True)
    shots = _screenshots_from_report(report or {})
    written: List[str] = []
    use_png = prefer_png and _pillow_available() and (_raqm_available() or _shaping_available())

    for shot in shots:
        # دائماً SVG (عربي RTL صالح يعرضه GitHub) + PNG إن توفرت الأدوات
        svg_path = os.path.join(out_dir, shot["id"] + ".svg")
        _render_svg(shot, svg_path)
        svg_written = svg_path
        if use_png:
            png_path = os.path.join(out_dir, shot["id"] + ".png")
            if _render_png(shot, png_path):
                written.append(png_path)
                written.append(svg_written)
                continue
        written.append(svg_written)

    # manifest
    import json
    manifest = {
        "app": "MultiPortalPlayer", "resolution": "%dx%d" % (W, H), "rtl": True, "language": "ar",
        "note": "لقطات مولّدة من نموذج الشاشة headless، وليست التقاطاً من Enigma2 حي",
        "files": [os.path.basename(p) for p in written],
    }
    with open(os.path.join(out_dir, "screenshots.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    return written


__all__ = ["render_screenshots", "W", "H", "PHONE_LTR"]
