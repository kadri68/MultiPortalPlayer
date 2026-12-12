# -*- coding: utf-8 -*-
"""
نموذج البيانات الموحّد (Unified Data Model) لمشروع MultiPortalPlayer.

كل المصادر (Stalker/Ministra، Xtream Codes، M3U/M3U8، ...) تُحوَّل إلى
كائن `Source` واحد. المفضلة تُمثَّل بـ `Favorite`، ونقاط الاستئناف
بـ `ResumePoint`. لا توجد أي تبعية خارجية؛ الكود متوافق مع Python 3.8+.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# أدوات مساعدة عامة
# ---------------------------------------------------------------------------

_MAC_CLEAN_RE = re.compile(r"[\s\-.]")
_HEX12_RE = re.compile(r"^[0-9A-F]{12}$")
_HEX_PAIR_RE = re.compile(r"^[0-9A-F]{2}$")
_SLUG_RE = re.compile(r"[^a-zA-Z0-9\u0600-\u06FF]+")


def utc_now() -> float:
    """وقت الآن بصيغة Unix epoch (ثوانٍ، فاصلة عشرية)."""
    return time.time()


def normalize_mac(value: Any) -> Optional[str]:
    """
    توحيد عنوان MAC إلى الصيغة `XX:XX:XX:XX:XX:XX` بأحرف كبيرة.

    يقبل `00-1a-79-xx-xx-xx`، `00:1a:79...`، `001A79XXXXXX`، `001a.79xx.xxxx`.
    إن لم يُتعرَّف على الصيغة يُعاد النص الأصلي مُنظَّفاً (لا يُرمى خطأ).
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    compact = _MAC_CLEAN_RE.sub("", text).upper()
    if _HEX12_RE.match(compact):
        compact = ":".join(compact[i:i + 2] for i in range(0, 12, 2))
    parts = compact.split(":")
    if len(parts) == 6 and all(_HEX_PAIR_RE.match(p) for p in parts):
        return ":".join(parts)
    # صيغة غير قياسية: نُعيدها كما هي لكن مُنظَّفة
    return re.sub(r"\s+", "", text)


def is_valid_mac(value: Any) -> bool:
    """هل القيمة عنوان MAC صالح بالصيغة القياسية؟"""
    mac = normalize_mac(value)
    if not mac:
        return False
    parts = mac.split(":")
    return len(parts) == 6 and all(_HEX_PAIR_RE.match(p) for p in parts)


def _slug(text: str) -> str:
    text = _SLUG_RE.sub("-", (text or "").strip()).strip("-").lower()
    return text or "source"


def _stable_id(name: str, url: Optional[str], mac: Optional[str],
               username: Optional[str] = None, password: Optional[str] = None,
               token: Optional[str] = None, profile: Optional[str] = None) -> str:
    # بيانات الحساب تدخل في بصمة المعرّف فقط (hash) حتى لا تتصادم حسابات
    # مختلفة على نفس المضيف/الاسم؛ لا تظهر القيم نفسها في المعرّف.
    base = "|".join([name or "", url or "", mac or "", username or "",
                     password or "", token or "", profile or ""])
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]
    return "%s-%s" % (_slug(name), digest)


def _stringify(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)):
        return str(value)
    return str(value).strip() or None


def _stringify_profile(value: Any) -> Optional[str]:
    """ملف تعريف Stalker قد يكون نصاً/رقماً أو كائناً؛ نحوّله لنص موحّد."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("id", "profile_id", "name", "profile_name", "title", "label"):
            if value.get(key) is not None:
                return str(value[key])
        try:
            return json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            return str(value)
    return str(value).strip() or None


def parse_bool(value: Any, default: bool = True) -> bool:
    """تحويل قيمة منطقية قادمة من JSON/TXT إلى bool بأمان."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("false", "0", "no", "off", "n", "disabled", "disable", "inactive"):
        return False
    if text in ("true", "1", "yes", "on", "y", "enabled", "enable", "active"):
        return True
    return default


# ---------------------------------------------------------------------------
# نوع المصدر
# ---------------------------------------------------------------------------

class SourceType(str, Enum):
    """أنواع المصادر المدعومة (قابلة للتوسع مستقبلاً)."""

    STALKER = "stalker"      # بوابات Stalker / Ministra (MAC + Token + Profile)
    XTREAM = "xtream"        # Xtream Codes (server + username + password)
    M3U = "m3u"              # قوائم M3U / M3U8 (رابط أو ملف محلي)
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: Any) -> "SourceType":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.UNKNOWN
        text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            # stalker / ministra
            "stalker": cls.STALKER,
            "ministra": cls.STALKER,
            "stalker_portal": cls.STALKER,
            "ministra_portal": cls.STALKER,
            "portal": cls.STALKER,
            "mag": cls.STALKER,
            # xtream
            "xtream": cls.XTREAM,
            "xtream_codes": cls.XTREAM,
            "xtreamcodes": cls.XTREAM,
            "xcodes": cls.XTREAM,
            "xcode": cls.XTREAM,
            "xtream_api": cls.XTREAM,
            # m3u
            "m3u": cls.M3U,
            "m3u8": cls.M3U,
            "m3u_playlist": cls.M3U,
            "playlist": cls.M3U,
            "iptv": cls.M3U,
            # unknown
            "unknown": cls.UNKNOWN,
            "auto": cls.UNKNOWN,
            "": cls.UNKNOWN,
        }
        return aliases.get(text, cls.UNKNOWN)

    def __str__(self) -> str:  # pragma: no cover - تحسين عرض
        return self.value


# أسماء مستعارة للحقول عند القراءة من JSON/TXT (مفاتيح غير قياسية شائعة)
_SOURCE_KEY_ALIASES: Dict[str, str] = {
    # الاسم
    "name": "name", "title": "name", "label": "name", "portal_name": "name",
    "source_name": "name", "playlist_name": "name",
    # النوع
    "type": "type", "kind": "type", "source_type": "type", "provider": "type",
    "portal_type": "type", "mode": "type",
    # الرابط
    "url": "url", "portal": "url", "portal_url": "url", "server": "url",
    "host": "url", "server_url": "url", "base_url": "url", "m3u_url": "url",
    "m3u": "url", "playlist_url": "url", "playlist": "url", "link": "url",
    "file": "url", "path": "url", "m3u8_url": "url",
    # stalker
    "mac": "mac", "mac_address": "mac", "macaddress": "mac", "mac_addr": "mac",
    "token": "token", "access_token": "token", "stalker_token": "token",
    "session_token": "token", "auth_token": "token", "session": "token",
    "profile": "profile", "profile_id": "profile", "profile_name": "profile",
    "portal_profile": "profile", "stalker_profile": "profile",
    # xtream
    "username": "username", "user": "username", "login": "username",
    "user_name": "username", "account": "username",
    "password": "password", "pass": "password", "pwd": "password",
    "secret": "password",
    # epg
    "epg": "epg_url", "epg_url": "epg_url", "xmltv": "epg_url",
    "xmltv_url": "epg_url", "tvg_url": "epg_url", "url_tvg": "epg_url",
    "epgurl": "epg_url",
    # متفرقات
    "user_agent": "user_agent", "useragent": "user_agent", "ua": "user_agent",
    "referrer": "referrer", "referer": "referrer", "http_referrer": "referrer",
    "timezone": "timezone", "tz": "timezone", "time_zone": "timezone",
    "language": "language", "lang": "language",
    "id": "id", "source_id": "id", "uid": "id",
    "enabled": "enabled", "active": "enabled", "is_enabled": "enabled",
    "extra": "extra", "meta": "extra", "metadata": "extra",
}

# المفاتيح التي لا تُعتبر "extra"
_SOURCE_KNOWN_KEYS = set(_SOURCE_KEY_ALIASES.values()) | {"disabled"}


# ---------------------------------------------------------------------------
# Source — النموذج الموحّد للمصدر
# ---------------------------------------------------------------------------

@dataclass
class Source:
    """مصدر بث موحّد (بوابة Stalker، خادم Xtream، قائمة M3U، ...)."""

    name: str
    type: SourceType = SourceType.UNKNOWN
    enabled: bool = True
    url: Optional[str] = None                 # رابط البوابة/الخادم/قائمة M3U/ملف محلي
    # Stalker / Ministra
    mac: Optional[str] = None                 # MAC
    token: Optional[str] = None               # Token
    profile: Optional[str] = None             # Profile
    # Xtream Codes
    username: Optional[str] = None
    password: Optional[str] = None
    # M3U
    epg_url: Optional[str] = None
    # خيارات اتصال عامة
    user_agent: Optional[str] = None
    referrer: Optional[str] = None
    timezone: Optional[str] = None
    language: Optional[str] = None
    # معرّف ثابت + بيانات إضافية
    id: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.type = SourceType.from_value(self.type)
        if self.name is None:
            self.name = ""
        self.name = str(self.name).strip()
        if isinstance(self.url, str):
            self.url = self.url.strip() or None
        if self.mac is not None:
            self.mac = normalize_mac(self.mac)
        if self.token is not None:
            self.token = _stringify(self.token)
        if self.profile is not None:
            self.profile = _stringify_profile(self.profile)
        if self.username is not None:
            self.username = _stringify(self.username)
        if self.password is not None:
            self.password = _stringify(self.password)
        if self.epg_url is not None:
            self.epg_url = _stringify(self.epg_url)
        if not self.name:
            self.name = self._derive_name()
        if not self.id:
            self.id = _stable_id(self.name, self.url, self.mac, self.username,
                                 self.password, self.token, self.profile)
        if self.extra is None:
            self.extra = {}

    # -- aliases توافق -----------------------------------------------------
    @property
    def portal(self) -> Optional[str]:
        """اسم بديل لـ `url` لبوابات Stalker."""
        return self.url

    @property
    def server(self) -> Optional[str]:
        """اسم بديل لـ `url` لخوادم Xtream."""
        return self.url

    @property
    def key(self) -> str:
        """مفتاح فريد مختصر للمصدر (للتخزين والمفضلة)."""
        return self.id or _stable_id(self.name, self.url, self.mac, self.username,
                                     self.password, self.token, self.profile)

    def _derive_name(self) -> str:
        if self.url:
            # اسم من المضيف أو اسم الملف
            match = re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://([^/]+)", self.url)
            if match:
                return match.group(1)
            base = self.url.rstrip("/").split("/")[-1]
            return base or self.url
        if self.mac:
            return "Portal %s" % self.mac
        return "Source"

    # -- التحويل -----------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["type"] = self.type.value if isinstance(self.type, SourceType) else str(self.type)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Source":
        if not isinstance(data, dict):
            raise TypeError("Source.from_dict expects a mapping, got %r" % type(data))

        known: Dict[str, Any] = {}
        extra: Dict[str, Any] = {}
        # ابدأ بـ extra القادم إن وُجد
        provided_extra = data.get("extra") or data.get("meta") or data.get("metadata")
        if isinstance(provided_extra, dict):
            extra.update(provided_extra)

        for raw_key, value in data.items():
            key = str(raw_key).strip().lower().replace("-", "_").replace(" ", "_")
            mapped = _SOURCE_KEY_ALIASES.get(key)
            if key == "disabled":
                known["enabled"] = not parse_bool(value, default=False)
                continue
            if mapped == "extra":
                continue
            if mapped is None:
                # مفتاح غير معروف → يُحفظ ضمن extra دون فقدانه
                extra[raw_key] = value
                continue
            known[mapped] = value

        # تطبيع النوع
        known["type"] = SourceType.from_value(known.get("type"))
        known["enabled"] = parse_bool(known.get("enabled"), default=True)
        # ملف التعريف (Profile)
        if "profile" in known:
            known["profile"] = _stringify_profile(known["profile"])
        # توحيد MAC
        if known.get("mac"):
            known["mac"] = normalize_mac(known["mac"])
        known["extra"] = extra

        name = known.pop("name", None) or ""
        return cls(name=str(name), **known)


# ---------------------------------------------------------------------------
# المفضلة (Favorites)
# ---------------------------------------------------------------------------

class FavoriteKind:
    CHANNEL = "channel"
    MOVIE = "movie"
    SERIES = "series"
    EPISODE = "episode"
    PORTAL = "portal"


@dataclass
class Favorite:
    """عنصر مفضّلة (قناة/فيلم/مسلسل/حلقة/بوابة)."""

    id: str
    key: str                                   # مفتاح فريد لمنع التكرار
    kind: str = FavoriteKind.CHANNEL
    name: str = ""
    source_id: Optional[str] = None
    source_name: Optional[str] = None
    external_id: Optional[str] = None          # معرّف العنصر لدى المزوّد
    url: Optional[str] = None
    logo: Optional[str] = None
    group: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    added_at: float = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.id:
            self.id = uuid.uuid4().hex
        if not self.key:
            self.key = self.make_key(self.kind, self.source_id, self.external_id, self.url, self.name)
        if self.extra is None:
            self.extra = {}

    @staticmethod
    def make_key(kind: str, source_id: Optional[str], external_id: Optional[str],
                 url: Optional[str], name: Optional[str]) -> str:
        identity = external_id or url or (name or "").strip().lower()
        return "|".join([(kind or "").lower(), source_id or "", identity])

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Favorite":
        known_keys = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs = {k: v for k, v in data.items() if k in known_keys}
        return cls(**kwargs)


# ---------------------------------------------------------------------------
# استئناف المشاهدة (Resume Playback)
# ---------------------------------------------------------------------------

@dataclass
class ResumePoint:
    """نقطة استئناف لفيلم/حلقة/قناة: الطابع الزمني + نسبة التقدم."""

    key: str
    position_seconds: float = 0.0
    duration_seconds: Optional[float] = None
    name: Optional[str] = None
    kind: Optional[str] = None                 # movie | episode | channel | ...
    source_id: Optional[str] = None
    source_name: Optional[str] = None
    updated_at: float = field(default_factory=utc_now)
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            self.position_seconds = max(0.0, float(self.position_seconds))
        except (TypeError, ValueError):
            self.position_seconds = 0.0
        if self.duration_seconds is not None:
            try:
                dur = float(self.duration_seconds)
                self.duration_seconds = dur if dur > 0 else None
            except (TypeError, ValueError):
                self.duration_seconds = None
        if self.extra is None:
            self.extra = {}

    @property
    def progress(self) -> Optional[float]:
        """نسبة التقدم 0.0..1.0 أو None إن لم تُعرف المدة."""
        if not self.duration_seconds:
            return None
        return max(0.0, min(1.0, self.position_seconds / self.duration_seconds))

    @property
    def progress_percent(self) -> Optional[float]:
        p = self.progress
        return None if p is None else round(p * 100.0, 2)

    @property
    def remaining_seconds(self) -> Optional[float]:
        if not self.duration_seconds:
            return None
        return max(0.0, self.duration_seconds - self.position_seconds)

    def is_finished(self, threshold: float = 0.95, trailing_seconds: float = 30.0) -> bool:
        """هل اكتملت المشاهدة؟ (إما حسب النسبة أو البقاء أقل من مدة بسيطة)."""
        progress = self.progress
        if progress is not None and progress >= threshold:
            return True
        remaining = self.remaining_seconds
        if remaining is not None and remaining <= trailing_seconds:
            return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResumePoint":
        known_keys = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs = {k: v for k, v in data.items() if k in known_keys}
        return cls(**kwargs)


__all__ = [
    "Source", "SourceType", "Favorite", "FavoriteKind", "ResumePoint",
    "normalize_mac", "is_valid_mac", "parse_bool", "utc_now",
    "_SOURCE_KEY_ALIASES",
]
