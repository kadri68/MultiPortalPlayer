# -*- coding: utf-8 -*-
"""
طبقة روابط التشغيل (player.stream_url).

تجهيز/بناء/تمرير روابط البث إلى **مشغلات Enigma2**، وتوليد مرجع خدمة
`eServiceReference`، مع دعم تحديد وضع المشغل وتمرير ترويسات/معطيات إضافية
**بأمان**، و**بدون كسر البيئة عند غياب وحدات `enigma`** (اختبار سطح مكتب/Termux).

أوضاع المشغل (`PlayerMode`):
- `AUTO`        : مشغل النظام 4097 افتراضياً (الأصلح للمباشر/HLS)؛ لا يُختار
  exteplayer3/5002 إلا عند وجود ترويسات مطلوبة وتوفر ServiceApp فعلياً.
- `EXTEPLAYER3` : ServiceApp exteplayer3، نوع خدمة **5002**.
- `GSTPLAYER`   : ServiceApp gstplayer، نوع خدمة **5001**.
- `SYSTEM`      : مشغل Enigma2 القياسي، نوع خدمة **4097** (`eServiceReference`).

يبني على `MediaItem` (المرحلة 2) + روابط نصية. Python 3.8+، بدون تبعيات خارجية.
"""
from __future__ import annotations

import concurrent.futures
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import quote

try:
    from ..providers.media import MediaItem
    from ..providers.http_client import run_async
    from ..redact import mask_secret, redact_text, redact_url
except ImportError:  # pragma: no cover
    from providers.media import MediaItem  # type: ignore
    from providers.http_client import run_async  # type: ignore
    from redact import mask_secret, redact_text, redact_url  # type: ignore

__all__ = [
    "PlayerMode", "StreamPlayback", "PLAYER_SERVICE_TYPES",
    "resolve_player_mode", "escape_service_url", "append_headers_to_url",
    "build_service_reference", "service_reference_with_headers",
    "enigma_service_reference", "play", "make_playback",
    "from_media_item", "resolve_player_url", "normalize_stream_url",
    "SYSTEM_SERVICE_TYPE", "EXTEPLAYER3_SERVICE_TYPE", "GSTPLAYER_SERVICE_TYPE",
]

SYSTEM_SERVICE_TYPE = 4097
EXTEPLAYER3_SERVICE_TYPE = 5002
GSTPLAYER_SERVICE_TYPE = 5001

PLAYER_SERVICE_TYPES: Dict["PlayerMode", int] = {}  # يُملأ بعد تعريف الـ enum

# ترويسات شائعة يمرّرها Enigma2/exteplayer3
HEADER_USER_AGENT = "User-Agent"
HEADER_REFERER = "Referer"


class PlayerMode(str, Enum):
    AUTO = "auto"
    EXTEPLAYER3 = "exteplayer3"
    GSTPLAYER = "gstplayer"
    SYSTEM = "system"

    @classmethod
    def from_value(cls, value: Any) -> "PlayerMode":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.AUTO
        t = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "auto": cls.AUTO, "": cls.AUTO, "detect": cls.AUTO,
            "exteplayer3": cls.EXTEPLAYER3, "exteplayer": cls.EXTEPLAYER3, "serviceapp": cls.EXTEPLAYER3,
            "5002": cls.EXTEPLAYER3,
            "gstplayer": cls.GSTPLAYER, "gstreamer": cls.GSTPLAYER, "5001": cls.GSTPLAYER,
            "system": cls.SYSTEM, "default": cls.SYSTEM, "e2": cls.SYSTEM, "standard": cls.SYSTEM,
            "4097": cls.SYSTEM, "eservicereference": cls.SYSTEM,
        }
        return aliases.get(t, cls.AUTO)

    def __str__(self) -> str:  # pragma: no cover
        return self.value


PLAYER_SERVICE_TYPES.update({
    PlayerMode.EXTEPLAYER3: EXTEPLAYER3_SERVICE_TYPE,
    PlayerMode.GSTPLAYER: GSTPLAYER_SERVICE_TYPE,
    PlayerMode.SYSTEM: SYSTEM_SERVICE_TYPE,
    PlayerMode.AUTO: SYSTEM_SERVICE_TYPE,
})


_SECRET_HEADER_NAMES = {
    "authorization", "proxy-authorization", "cookie", "set-cookie",
    "x-api-key", "api-key", "apikey", "x-auth-token", "auth-token",
    "token", "password", "x-password",
}


def _redacted_headers(headers: Optional[Dict[str, str]]) -> Dict[str, str]:
    """ترويسات آمنة للعرض: قيم السرية منها مقنّعة، وغيرها منقّحة النص."""
    out: Dict[str, str] = {}
    for key, value in (headers or {}).items():
        if str(key).strip().lower() in _SECRET_HEADER_NAMES:
            out[key] = mask_secret(value)
        else:
            out[key] = redact_text(value)
    return out


def _redacted_extra(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: (mask_secret(v)
                    if str(k).strip().lower() in _SECRET_HEADER_NAMES
                    else _redacted_extra(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redacted_extra(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


@dataclass
class StreamPlayback:
    """تمثيل تشغيل جاهز."""
    url: str
    name: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    mode: PlayerMode = PlayerMode.AUTO
    # None = يُشتق من mode عند الإنشاء (حتى الإنشاء المباشر بلا make_playback).
    service_type: Optional[int] = None
    service_reference: str = ""
    url_with_headers: str = ""
    service_reference_with_headers: str = ""
    subtitles: List[Any] = field(default_factory=list)   # مسارات/مسارات ترجمة
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.mode = PlayerMode.from_value(self.mode)
        if self.service_type is None:
            # AUTO لا يعني 5002 لمجرد وجود ServiceApp؛ الترويسات فقط تبرره.
            self.mode = resolve_player_mode(self.mode, headers=self.headers)
            self.service_type = PLAYER_SERVICE_TYPES.get(self.mode, SYSTEM_SERVICE_TYPE)
        else:
            self.service_type = int(self.service_type)
        if not self.service_reference:
            self.service_reference = build_service_reference(
                self.url, name=self.name, mode=self.mode, service_type=self.service_type,
                headers=self.headers, inline_headers=True)
        if not self.url_with_headers:
            self.url_with_headers = append_headers_to_url(self.url, self.headers) if self.headers else self.url
        if not self.service_reference_with_headers:
            self.service_reference_with_headers = build_service_reference(
                self.url, name=self.name, mode=self.mode, service_type=self.service_type,
                headers=self.headers, inline_headers=True)

    def to_dict(self) -> Dict[str, Any]:
        """قاموس آمن للعرض/السجل/المحاكاة — ليس للتشغيل ولا لإعادة البناء.

        الرابط منقّح (بيانات Xtream/التوكنات)، الترويسات السرية مقنّعة،
        ومراجع الخدمة والرابط-مع-الترويسات تُبنى من النسخ المنقّحة حتى
        لا يتسرب السر بصيغة مهربّة (percent-encoded).
        """
        safe_url = redact_url(self.url)
        safe_headers = _redacted_headers(self.headers)
        return {
            "url": safe_url, "name": redact_text(self.name),
            "headers": safe_headers,
            "mode": self.mode.value, "service_type": self.service_type,
            "service_reference": build_service_reference(
                safe_url, name=self.name, mode=self.mode,
                service_type=self.service_type, headers=None),
            "url_with_headers": (append_headers_to_url(safe_url, safe_headers)
                                 if safe_headers else safe_url),
            "service_reference_with_headers": build_service_reference(
                safe_url, name=self.name, mode=self.mode,
                service_type=self.service_type, headers=safe_headers,
                inline_headers=True),
            "subtitles": _redacted_extra(list(self.subtitles)),
            "extra": _redacted_extra(dict(self.extra)),
        }


# ---------------------------------------------------------------------------
# وضع المشغل
# ---------------------------------------------------------------------------

def _serviceapp_available() -> bool:
    """
    كشف **ServiceApp** (exteplayer3/gstplayer) بأمان، مع fallback على النظام.

    OpenATV: ServiceApp غالباً `Plugins.Extensions.ServiceApp`. لا نفترض أن وجود
    `enigma` يعني توفر المشغلين 5002/5001. نتحقق من import ومن مجلد البلاجن.
    """
    try:
        from enigma import eServiceReference  # noqa: F401
    except Exception:  # noqa: BLE001
        return False

    try:
        import importlib
        import sys

        for module_name in (
            "Plugins.Extensions.ServiceApp",
            "Plugins.Extensions.ServiceApp.plugin",
            "Plugins.Extensions.ServiceApp.ServiceApp",
        ):
            try:
                importlib.import_module(module_name)
                return True
            except Exception:  # noqa: BLE001
                pass

        enigma_roots = [p for p in sys.path if p]
        enigma_roots.append("/usr/lib/enigma2/python")
        # مشروع MultiPortalPlayer = Plugins/Extensions/MultiPortalPlayer
        try:
            extensions_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            if os.path.isdir(os.path.join(extensions_dir, "ServiceApp")):
                return True
            enigma_roots.append(os.path.dirname(os.path.dirname(extensions_dir)))  # python root
        except Exception:  # noqa: BLE001
            pass

        for root in enigma_roots:
            try:
                service_app_dir = os.path.join(root, "Plugins", "Extensions", "ServiceApp")
                if os.path.isdir(service_app_dir):
                    return True
                # root قد يكون .../Plugins/Extensions مباشرة
                if os.path.isdir(os.path.join(root, "ServiceApp")) and os.path.basename(os.path.normpath(root)) == "Extensions":
                    return True
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return False
    return False


def resolve_player_mode(mode: Union[str, PlayerMode, None] = None,
                        headers: Optional[Dict[str, str]] = None) -> PlayerMode:
    """تحديد وضع المشغل.

    `auto` = SYSTEM/4097 افتراضياً، خصوصاً للقنوات المباشرة وHLS. لا يُستخدم
    exteplayer3/5002 تلقائياً إلا إذا وُجدت ترويسات يجب تمريرها inline
    وكان ServiceApp متوفراً فعلياً؛ مجرد وجود مجلده لا يكفي لتغيير المشغل.
    """
    pm = PlayerMode.from_value(mode)
    if pm is not PlayerMode.AUTO:
        return pm
    if headers and _serviceapp_available():
        return PlayerMode.EXTEPLAYER3
    return PlayerMode.SYSTEM


def service_type_for(mode: Union[str, PlayerMode, None], service_type: Optional[int] = None,
                     headers: Optional[Dict[str, str]] = None) -> int:
    if service_type is not None:
        return int(service_type)
    pm = resolve_player_mode(mode, headers=headers)
    return PLAYER_SERVICE_TYPES.get(pm, SYSTEM_SERVICE_TYPE)


# ---------------------------------------------------------------------------
# تهيئة الروابط + الترويسات
# ---------------------------------------------------------------------------

def normalize_stream_url(url: Optional[str]) -> str:
    """تنظيف الرابط (مسافات/اقتباسات)."""
    if url is None:
        return ""
    return str(url).strip().strip('"').strip("'").strip()


def escape_service_url(url: str, safe: str = "") -> str:
    """تهريب رابط الخدمة لحقل URL في eServiceReference بصيغة البوكيهات.

    الصيغة القياسية مثلاً:
    ``4097:0:1:0:0:0:0:0:0:0:http%3a//host:8080/live.m3u8?x=1:Name``

    أي يُهرَّب ``:`` فقط إلى ``%3a`` حتى لا ينكسر تقسيم الحقول، وتبقى
    ``//`` والمسار والمنفذ والاستعلام كما هي. الترميز الكامل
    (``http%3A%2F%2F...``) يجعل بعض صور Enigma2 لا تتعرف على الرابط.
    المسافات وأسطر جديدة فقط تُنظَّف/تُرمَّز لأنها غير صالحة في المرجع.
    """
    text = normalize_stream_url(url).replace("\r", "").replace("\n", "")
    return text.replace(" ", "%20").replace(":", "%3a")


def _safe_header_value(value: Any) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ").replace("|", " ")
    return quote(text, safe="")


def append_headers_to_url(url: str, headers: Optional[Dict[str, str]]) -> str:
    """
    إضافة ترويسات بأسلوب Kodi/exteplayer3: `url|K=V&K=V`. (آمن؛ لا يكسر البيئة.)
    """
    url = normalize_stream_url(url)
    if not headers:
        return url
    pairs = []
    for k, v in headers.items():
        if v is None:
            continue
        pairs.append("%s=%s" % (_safe_header_value(k), _safe_header_value(v)))
    if not pairs:
        return url
    return url + "|" + "&".join(pairs)


def _collect_headers(headers: Optional[Dict[str, str]],
                     user_agent: Optional[str] = None,
                     referer: Optional[str] = None) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if headers:
        out.update({str(k): str(v) for k, v in headers.items() if v is not None})
    if user_agent:
        out[HEADER_USER_AGENT] = user_agent
    if referer:
        out[HEADER_REFERER] = referer
    return out


def _escape_service_name(name: Optional[str]) -> str:
    """اسم مقروء في المرجع؛ تُستبدل فواصل الحقول فقط بمسافة."""
    return (name or "").replace("\r", " ").replace("\n", " ") \
        .replace(":", " ").replace("|", " ").strip()


def build_service_reference(url: str, *, name: str = "", mode: Union[str, PlayerMode, None] = None,
                            service_type: Optional[int] = None, headers: Optional[Dict[str, str]] = None,
                            inline_headers: bool = False, user_agent: Optional[str] = None,
                            referer: Optional[str] = None) -> str:
    """
    بناء سلسلة `eServiceReference`:
    `TYPE:0:1:0:0:0:0:0:0:0:ESCAPED_URL:NAME`.

    مع `inline_headers=True` تُلحَق الترويسات بنمط Kodi (`url|K=V&K=V`)
    فقط عند نوع الخدمة 5002؛ غير ذلك تُهمل حتى لا يفسد رابط 4097.
    """
    base_url = normalize_stream_url(url)
    hdrs = _collect_headers(headers, user_agent=user_agent, referer=referer)
    stype = service_type_for(mode, service_type, headers=hdrs if inline_headers else None)
    # الترويسات inline صيغة exteplayer3 فقط؛ تمريرها لمشغل النظام يكسر الرابط.
    use_inline = bool(inline_headers and hdrs and stype == EXTEPLAYER3_SERVICE_TYPE)
    ref_url = append_headers_to_url(base_url, hdrs) if use_inline else base_url
    escaped = escape_service_url(ref_url)
    escaped_name = _escape_service_name(name)
    return "%d:0:1:0:0:0:0:0:0:0:%s:%s" % (stype, escaped, escaped_name)


def service_reference_with_headers(url: str, headers: Optional[Dict[str, str]], *,
                                   name: str = "", mode: Union[str, PlayerMode, None] = None,
                                   service_type: Optional[int] = None,
                                   user_agent: Optional[str] = None, referer: Optional[str] = None) -> str:
    """مرجع خدمة مع تمرير الترويسات بأسلوب Kodi (5002 ما لم يُحدَّد غيره)."""
    if mode is None and service_type is None:
        mode = PlayerMode.EXTEPLAYER3
    return build_service_reference(url, name=name, mode=mode, service_type=service_type,
                                   headers=headers, inline_headers=True,
                                   user_agent=user_agent, referer=referer)


def enigma_service_reference(url: str, *, name: str = "", mode: Union[str, PlayerMode, None] = None,
                             service_type: Optional[int] = None, headers: Optional[Dict[str, str]] = None,
                             inline_headers: bool = False, user_agent: Optional[str] = None,
                             referer: Optional[str] = None) -> Any:
    """
    بناء كائن `enigma.eServiceReference` إن وُجدت وحدة `enigma`؛ وإلا يُعاد
    نص المرجع (لا يُكسر التشغيل على سطح المكتب/Termux).
    """
    ref_str = build_service_reference(url, name=name, mode=mode, service_type=service_type,
                                      headers=headers, inline_headers=inline_headers,
                                      user_agent=user_agent, referer=referer)
    try:
        from enigma import eServiceReference
    except Exception:  # noqa: BLE001
        return ref_str
    try:
        return eServiceReference(ref_str)
    except Exception:  # noqa: BLE001
        return ref_str


# ---------------------------------------------------------------------------
# بناء التشغيل من MediaItem / روابط
# ---------------------------------------------------------------------------

def make_playback(url: str, *, name: str = "", headers: Optional[Dict[str, str]] = None,
                  mode: Union[str, PlayerMode, None] = None, service_type: Optional[int] = None,
                  user_agent: Optional[str] = None, referer: Optional[str] = None,
                  subtitles: Optional[List[Any]] = None, extra: Optional[Dict[str, Any]] = None,
                  **_: Any) -> StreamPlayback:
    """بناء `StreamPlayback` من رابط + خيارات."""
    hdrs = _collect_headers(headers, user_agent=user_agent, referer=referer)
    pm = resolve_player_mode(mode, headers=hdrs)
    stype = service_type_for(pm, service_type, headers=hdrs)
    return StreamPlayback(
        url=normalize_stream_url(url), name=name, headers=hdrs, mode=pm, service_type=stype,
        subtitles=list(subtitles or []), extra=dict(extra or {}),
    )


def from_media_item(item: MediaItem, *, mode: Union[str, PlayerMode, None] = None,
                    headers: Optional[Dict[str, str]] = None, service_type: Optional[int] = None,
                    user_agent: Optional[str] = None, referer: Optional[str] = None,
                    stream_url: Optional[str] = None) -> StreamPlayback:
    """تحويل `MediaItem` (مرحلة 2) إلى `StreamPlayback`."""
    url = stream_url or item.stream_url or ""
    hdrs = dict(item.headers or {})
    if headers:
        hdrs.update(headers)
    name = item.name
    return make_playback(
        url, name=name, headers=hdrs, mode=mode, service_type=service_type,
        user_agent=user_agent, referer=referer,
        extra={"kind": item.kind.value, "source_id": item.source_id, "provider": item.provider,
               "id": item.id, "stream_id": item.stream_id},
    )


def resolve_player_url(item_or_url: Union[MediaItem, str, None], *, provider: Any = None,
                       mode: Union[str, PlayerMode, None] = None, headers: Optional[Dict[str, str]] = None,
                       service_type: Optional[int] = None, user_agent: Optional[str] = None,
                       referer: Optional[str] = None, type_: Optional[str] = None) -> StreamPlayback:
    """
    حلّ الرابط النهائي ثم بناء `StreamPlayback`.

    إن مُرِّر `MediaItem` بـ `cmd` وبلا `stream_url` ومع `provider` (Stalker)،
    يُستخدم `provider.resolve_stream_url(...)`.
    """
    item: Optional[MediaItem] = item_or_url if isinstance(item_or_url, MediaItem) else None
    url: Optional[str] = None
    if item is not None:
        url = item.stream_url
        if not url and provider is not None and hasattr(provider, "resolve_stream_url"):
            resolved = provider.resolve_stream_url(item, type_=type_) if type_ else provider.resolve_stream_url(item)
            url = resolved
        if not url:
            url = item.stream_url or item.cmd or ""
    else:
        url = normalize_stream_url(item_or_url)

    if item is not None:
        return from_media_item(item, mode=mode, headers=headers, service_type=service_type,
                               user_agent=user_agent, referer=referer, stream_url=url)
    return make_playback(url or "", mode=mode, headers=headers, service_type=service_type,
                         user_agent=user_agent, referer=referer)


def play(session: Any, playback: Union[StreamPlayback, str], *, use_headers_reference: bool = False,
         stalker_provider: Any = None) -> bool:
    """
    تشغيل عبر Enigma2 `session.nav.playService(eServiceReference)`.

    بدون وحدات `enigma`/جلسة → لا يُكسر؛ يُعاد `False`. (مرجع الخدمة موجود في `playback`.)
    """
    if isinstance(playback, str):
        playback = make_playback(playback)
    if stalker_provider is not None and not playback.url:
        resolve = getattr(stalker_provider, "resolve_stream_url", None)
        if callable(resolve):
            try:
                resolved = resolve(playback)
            except Exception:  # noqa: BLE001
                resolved = None
            if resolved:
                playback = make_playback(str(resolved), name=playback.name,
                                         headers=playback.headers, mode=playback.mode)
    # الترويسات inline مع 5002 فقط؛ use_headers_reference لا يكسر 4097.
    inline = bool(playback.headers and playback.service_type == EXTEPLAYER3_SERVICE_TYPE)
    ref = enigma_service_reference(
        playback.url, name=playback.name, mode=playback.mode, service_type=playback.service_type,
        headers=playback.headers, inline_headers=inline,
    )
    valid = getattr(ref, "valid", None)
    if callable(valid):
        try:
            if not valid():
                return False
        except Exception:  # noqa: BLE001
            return False
    try:
        nav = session.nav  # type: ignore[attr-defined]
        nav.playService(ref)
        return True
    except Exception:  # noqa: BLE001
        return False
