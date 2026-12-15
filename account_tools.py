# -*- coding: utf-8 -*-
"""استيراد ذكي لحسابات Xtream/Stalker من نص غير منظم + فحص الصلاحية.

Stalker: يُربط الهوست بعنوان MAC بالقرب في السطر/الكتلة نفسها، لا بترتيب
الظهور في الملف كله. تُقبل صيغ الهوست الشائعة (مع/بلا مخطط، IP، منفذ،
مسارات /c و/stalker_portal و/ministra وserver/load.php) وصيغ MAC الشائعة
(بنقطتين أو شرطة أو نقطة أو مسافة أو بلا فواصل).
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

try:
    from .models import Source, SourceType
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore

_URL_RE = re.compile(r"https?://[^\s\"'<>|]+", re.IGNORECASE)
# MAC: 00:1A:79:AA:BB:CC / 00-1A-... / 00.1A.... / 001A.79AA.BBCC /
# بمسافات / بلا فواصل (12 خانة hex).
_MAC_RE = re.compile(
    r"(?<![0-9A-Fa-f])(?:"
    r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}"
    r"|(?:[0-9A-Fa-f]{2}\.){5}[0-9A-Fa-f]{2}"
    r"|[0-9A-Fa-f]{4}(?:\.[0-9A-Fa-f]{4}){2}"
    r"|(?:[0-9A-Fa-f]{2} ){5}[0-9A-Fa-f]{2}"
    r"|[0-9A-Fa-f]{12}"
    r")(?![0-9A-Fa-f])")
# هوست بلا مخطط: اسم نطاق أو IP، منفذ اختياري، مسار اختياري.
_BARE_HOST_RE = re.compile(
    r"(?<![\w@.-])"
    r"(?:(?:\d{1,3}\.){3}\d{1,3}"
    r"|(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}"
    r"|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)"
    r"(?::\d{2,5})?"
    r"(?:/[^\s\"'<>|,;)\]]*)?")
_PORTAL_HINTS = ("stalker", "ministra", "portal", "/mag", "load.php")
_MAC_LABEL_RE = re.compile(r"(mac|ماك)\s*[:=]?\s*$", re.IGNORECASE)
_HOST_LABEL_RE = re.compile(
    r"(portal|server|host|url|stalker|ministra|بوابة|الهوست|الخادم|الرابط)"
    r"\s*[:=]?\s*$", re.IGNORECASE)


def _clean_url(url: str) -> str:
    return url.rstrip(").,;\"'")


def normalize_mac_value(raw: str) -> Optional[str]:
    """توحيد أي صيغة MAC إلى AA:BB:CC:DD:EE:FF أو None إن لم تكن صالحة."""
    digits = re.sub(r"[^0-9A-Fa-f]", "", raw or "")
    if len(digits) != 12:
        return None
    mac = ":".join(digits[i:i + 2].upper() for i in range(0, 12, 2))
    if mac in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
        return None
    return mac


def canonical_portal_url(raw: str) -> str:
    """توحيد رابط بوابة Stalker: مخطط افتراضي، هوست صغير، بلا /index.html."""
    text = _clean_url(str(raw or "").strip())
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    parsed = urlparse(text)
    scheme = (parsed.scheme or "http").lower()
    netloc = (parsed.netloc or "").lower()
    path = parsed.path or ""
    low = path.lower()
    for suffix in ("/c/index.html", "/index.html"):
        if low.endswith(suffix):
            path = path[: -len("/index.html")]
            break
    path = path.rstrip("/")
    return "%s://%s%s" % (scheme, netloc, path)


def _is_xtream_url(url: str) -> bool:
    low = url.lower()
    return ("get.php" in low or "player_api.php" in low
            or ("username=" in low and "password=" in low))


def _is_m3u_url(url: str) -> bool:
    path = urlparse(url if "://" in url else "http://" + url).path.lower()
    return path.endswith((".m3u", ".m3u8"))


def _portal_strength(url: str, labeled: bool) -> int:
    """2 = بوابة مؤكدة بالمسار، 1 = هوست محتمل، 0 = ليس بوابة."""
    if _is_xtream_url(url) or _is_m3u_url(url):
        return 0
    parsed = urlparse(url if "://" in url else "http://" + url)
    host = parsed.hostname or ""
    if not host or "." not in host and host != "localhost":
        # اسم وحيد بلا نطاق: لا يُقبل إلا بمسار بوابة صريح أو تسمية.
        path = (parsed.path or "").lower()
        if not (labeled or any(h in path for h in _PORTAL_HINTS)
                or path.rstrip("/").endswith("/c")):
            return 0
    if re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", host):
        if any(int(part) > 255 for part in host.split(".")):
            return 0
    path = (parsed.path or "").lower()
    if (any(hint in path for hint in _PORTAL_HINTS)
            or path.rstrip("/").endswith("/c") or "/c/" in path):
        return 2
    if labeled:
        return 2
    return 1


def _xtream_from_url(url: str) -> Optional[Source]:
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    user = (qs.get("username") or [None])[0]
    password = (qs.get("password") or [None])[0]
    if not user or not password:
        return None
    server = "%s://%s" % (parsed.scheme, parsed.netloc)
    return Source(name=parsed.hostname or server, type=SourceType.XTREAM,
                  url=server, username=user, password=password)


def _line_no(text: str, pos: int) -> int:
    return text.count("\n", 0, pos)


_MONTHS = {name: index + 1 for index, name in enumerate((
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december"))}
_MONTHS.update({name[:3]: number for name, number in list(_MONTHS.items())})


def _expiry_hint_near(text: str, mac_item: Dict[str, Any]) -> Optional[int]:
    """تاريخ مكتوب بجانب MAC في سطره نفسه (صيغة صفحات Stalker)."""
    line_start = text.rfind("\n", 0, mac_item["start"]) + 1
    line_end = text.find("\n", mac_item["end"])
    if line_end < 0:
        line_end = len(text)
    line = text[line_start:line_end]
    # March 23, 2027 / 23 March 2027
    match = re.search(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})",
                      line)
    if match and match.group(1).lower() in _MONTHS:
        return parse_expiry_value("%04d-%02d-%02d" % (
            int(match.group(3)), _MONTHS[match.group(1).lower()],
            int(match.group(2))))
    match = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})",
                      line)
    if match and match.group(2).lower() in _MONTHS:
        return parse_expiry_value("%04d-%02d-%02d" % (
            int(match.group(3)), _MONTHS[match.group(2).lower()],
            int(match.group(1))))
    # تواريخ رقمية بجانب MAC
    match = re.search(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\b",
                      line)
    if match:
        return parse_expiry_value(match.group(1))
    return None


def smart_extract(text: str) -> Tuple[List[Source], Dict[str, int]]:
    """تصفية حسابات من نص مخلوط مع ربط Stalker بالقرب لا بالترتيب العام.

    يعيد (المصادر، تقرير) حيث التقرير يعدّ ما قُبل وما تُرك ناقصاً.
    """
    report = {"xtream": 0, "stalker": 0, "duplicates": 0, "incomplete": 0}
    sources: List[Source] = []
    seen = set()

    def add(src: Source) -> None:
        if src.type == SourceType.STALKER:
            src.url = canonical_portal_url(src.url or "")
            src.mac = normalize_mac_value(src.mac or "") or src.mac
        key = (src.type, (src.url or "").rstrip("/").lower(),
               (src.username or "").lower(), src.password or "",
               (src.mac or "").upper())
        if key in seen:
            report["duplicates"] += 1
            return
        seen.add(key)
        sources.append(src)
        report["xtream" if src.type == SourceType.XTREAM else "stalker"] += 1

    text = text or ""
    if not text.strip():
        return sources, report

    # --- Xtream أولاً، وحجز مواضع روابطه حتى لا تُقرأ بوابات --------------
    consumed: List[Tuple[int, int]] = []
    for match in _URL_RE.finditer(text):
        url = _clean_url(match.group(0))
        if _is_xtream_url(url):
            consumed.append((match.start(), match.end()))
            src = _xtream_from_url(url)
            if src is not None:
                add(src)
            else:
                report["incomplete"] += 1

    def _consumed(start: int, end: int) -> bool:
        return any(start < c_end and end > c_start
                   for c_start, c_end in consumed)

    # --- عناوين MAC بمواضعها ---------------------------------------------
    macs: List[Dict[str, Any]] = []
    for match in _MAC_RE.finditer(text):
        raw = match.group(0)
        # 12 خانة بلا فواصل وبلا حرف A-F قد تكون رقماً عادياً؛
        # لا تُقبل إلا بتسمية MAC صريحة قبلها.
        if re.fullmatch(r"[0-9]{12}", raw):
            before = text[max(0, match.start() - 24):match.start()]
            if not _MAC_LABEL_RE.search(before):
                continue
        mac = normalize_mac_value(raw)
        if mac:
            macs.append({"mac": mac, "start": match.start(),
                         "end": match.end(),
                         "line": _line_no(text, match.start())})

    # --- مرشحو البوابات بمواضعهم ------------------------------------------
    portals: List[Dict[str, Any]] = []
    portal_spans: List[Tuple[int, int]] = []

    mac_spans = [(m["start"], m["end"]) for m in macs]

    def _add_portal(raw: str, start: int, end: int) -> None:
        if _consumed(start, end):
            return
        # أجزاء عنوان MAC نفسه ليست هوستات.
        if any(start < m_end and end > m_start
               for m_start, m_end in mac_spans):
            return
        if any(start < p_end and end > p_start
               for p_start, p_end in portal_spans):
            return
        before = text[max(0, start - 32):start]
        labeled = bool(_HOST_LABEL_RE.search(before))
        strength = _portal_strength(raw, labeled)
        if strength == 0:
            return
        url = canonical_portal_url(raw)
        if not urlparse(url).hostname:
            return
        portal_spans.append((start, end))
        portals.append({"url": url, "start": start, "end": end,
                        "line": _line_no(text, start),
                        "strength": strength, "labeled": labeled})

    for match in _URL_RE.finditer(text):
        _add_portal(_clean_url(match.group(0)), match.start(), match.end())
    for match in _BARE_HOST_RE.finditer(text):
        raw = _clean_url(match.group(0))
        # تجاهل الكلمات المفردة بلا نقطة ولا منفذ ولا مسار.
        if "." not in raw and ":" not in raw and "/" not in raw:
            continue
        # تجاهل أسماء الملفات الشائعة التي تشبه الهوست.
        if re.search(r"\.(txt|m3u8?|json|xml|png|jpg|jpeg|mp4|ts)$",
                     raw, re.IGNORECASE):
            continue
        _add_portal(raw, match.start(), match.end())

    if not macs and not portals:
        return sources, report

    # --- الربط بالأقسام: البوابة عنوان قسم يبقى سارياً حتى بوابة جديدة ---
    # صيغة صفحات الويب الشائعة: رابط بوابة، ثم أسطر MAC + تاريخ مفصولة
    # بأسطر فارغة، ثم بوابة جديدة. الأسطر الفارغة والتواريخ وضجيج الصفحة
    # لا تقطع القسم.
    paired_macs = set()
    paired_portals = set()

    def _pair(portal: Dict[str, Any], mac_item: Dict[str, Any]) -> bool:
        # هوست محتمل (قوة 1) لا يرتبط إلا في سطر MAC نفسه أو بتسمية.
        if portal["strength"] < 2 and not portal["labeled"] \
                and portal["line"] != mac_item["line"]:
            return False
        paired_macs.add(mac_item["start"])
        paired_portals.add(portal["start"])
        host = urlparse(portal["url"]).hostname or portal["url"]
        extra = {}
        hint = _expiry_hint_near(text, mac_item)
        if hint:
            extra["expiry_hint"] = hint
        add(Source(name=host, type=SourceType.STALKER,
                   url=portal["url"], mac=mac_item["mac"], extra=extra))
        return True

    events = sorted(
        [("portal", p["start"], p) for p in portals]
        + [("mac", m["start"], m) for m in macs],
        key=lambda entry: entry[1])
    current_portal: Optional[Dict[str, Any]] = None
    pending_portals: List[Dict[str, Any]] = []  # بوابات منذ آخر MAC
    pending_macs: List[Dict[str, Any]] = []     # MAC قبل أي بوابة
    for kind, _pos, item in events:
        if kind == "portal":
            if item["strength"] >= 2 or item["labeled"]:
                current_portal = item
                if item["url"] not in [p["url"] for p in pending_portals]:
                    pending_portals.append(item)
                # MAC سبق البوابة بسطرين كحد أقصى يتبعها؛ أبعد من
                # ذلك ضجيج صفحة لا يُربط ببوابة لاحقة.
                if pending_macs:
                    for mac_item in pending_macs:
                        if item["line"] - mac_item["line"] <= 2:
                            _pair(item, mac_item)
                    pending_macs = []
                    pending_portals = []
            else:
                # هوست محتمل: يُحفظ لاحتمال MAC في سطره نفسه فقط.
                item["_weak_pending"] = True
                pending_portals.append(item)
            continue
        # MAC
        weak_same_line = [p for p in pending_portals
                          if p["strength"] < 2 and not p["labeled"]
                          and p["line"] == item["line"]]
        strong_pending = [p for p in pending_portals
                          if p["strength"] >= 2 or p["labeled"]]
        if weak_same_line and not strong_pending:
            for portal in weak_same_line:
                _pair(portal, item)
        elif len(strong_pending) > 1:
            # عدة بوابات ثم MAC واحد: يتبعها كلها.
            for portal in strong_pending:
                _pair(portal, item)
        elif current_portal is not None:
            _pair(current_portal, item)
        else:
            pending_macs.append(item)
        pending_portals = []

    report["incomplete"] += len([m for m in macs
                                 if m["start"] not in paired_macs])
    report["incomplete"] += len([p for p in portals
                                 if p["strength"] >= 2
                                 and p["start"] not in paired_portals])
    return sources, report


_EXPIRY_KEYS = {
    "end_date", "expire_date", "expiry_date", "exp_date", "expiry",
    "expire", "expires", "expires_at", "valid_until", "valid_to",
    "tariff_expire", "tariff_end_date", "tariff_expires", "account_expire",
    "subscription_end", "subscription_expire", "date_end", "end",
    "expirydate", "expiredate", "enddate",
}


def parse_expiry_value(value: Any) -> Optional[int]:
    """تحويل تاريخ صلاحية (epoch/ملي ثانية/نصي) إلى epoch أو None."""
    if value in (None, "", 0, "0"):
        return None
    try:
        number = float(str(value).strip())
        if number > 100000000000:      # epoch بالملي ثانية
            number = number / 1000.0
        if number > 1000000000:
            return int(number)
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    # قصّ المنطقة الزمنية/الكسور من صيغ ISO قبل التحليل.
    text = re.sub(r"(\d{2}:\d{2}:\d{2})\.\d+", r"\1", text)
    text = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", text).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
                "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y",
                "%d.%m.%Y", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S",
                "%m/%d/%Y", "%Y-%m-%dT%H:%M"):
        try:
            return int(time.mktime(time.strptime(text, fmt)))
        except ValueError:
            continue
    return None


def find_expiry(data: Any, _depth: int = 0) -> Optional[int]:
    """البحث عن تاريخ انتهاء داخل رد get_profile بكل مستوياته."""
    if _depth > 6:
        return None
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).strip().lower() in _EXPIRY_KEYS:
                expires = parse_expiry_value(value)
                if expires:
                    return expires
        for value in data.values():
            expires = find_expiry(value, _depth + 1)
            if expires:
                return expires
    elif isinstance(data, (list, tuple)):
        for value in data:
            expires = find_expiry(value, _depth + 1)
            if expires:
                return expires
    return None


def expiry_label(expires_at: Optional[int], now: Optional[float] = None,
                 lang: str = "ar") -> str:
    if not expires_at:
        return "الصلاحية غير معروفة" if lang == "ar" else "Expiry unknown"
    now = now or time.time()
    date = time.strftime("%d-%m-%Y", time.localtime(expires_at))
    days = int((expires_at - now) // 86400)
    if days < 0:
        return ("منتهي %s" % date) if lang == "ar" else ("Expired %s" % date)
    # شريط صغير أنيق: 5 نقاط فقط، لا مستطيلات عريضة.
    filled = max(0, min(5, int(round(days * 5 / 365))))
    bar = "●" * filled + "○" * (5 - filled)
    if lang == "ar":
        return "ينتهي %s (باقي %d يوم) %s" % (date, days, bar)
    return "Expires %s (%d days left) %s" % (date, days, bar)


def check_source_expiry(source: Source) -> Dict[str, Any]:
    """فحص حساب واحد: يعيد {ok, expires_at, error} دون تسريب أسرار."""
    try:
        if source.type == SourceType.XTREAM:
            try:
                from .providers.xtream import XtreamProvider
            except ImportError:
                from providers.xtream import XtreamProvider  # type: ignore
            provider = XtreamProvider(source, timeout=5, retries=0)
            account = provider.account() or {}
            expires = find_expiry(account.get("user_info") or account)
            return {"ok": True, "expires_at": expires, "error": None}
        if source.type == SourceType.STALKER:
            try:
                from .providers.stalker import StalkerProvider
            except ImportError:
                from providers.stalker import StalkerProvider  # type: ignore
            provider = StalkerProvider(source, timeout=5, retries=0)
            # مصافحة ثم get_profile فعلياً؛ التاريخ داخل رد البروفايل
            # (غالباً متداخلاً)، لا في أعلى portal_info.
            provider.authenticate()
            profile = provider.get_profile()
            expires = find_expiry(profile)
            if expires is None:
                expires = find_expiry(
                    getattr(provider, "profile_info", None))
            if expires is None:
                # تاريخ مكتوب بجانب MAC عند الاستيراد، إن لم يرسل الخادم تاريخاً.
                hint = (getattr(source, "extra", None) or {}).get(
                    "expiry_hint")
                expires = parse_expiry_value(hint)
            return {"ok": True, "expires_at": expires, "error": None}
    except Exception as exc:  # noqa: BLE001 - نتيجة فحص لا إسقاط
        return {"ok": False, "expires_at": None,
                "error": exc.__class__.__name__}
    return {"ok": False, "expires_at": None, "error": "unsupported"}
