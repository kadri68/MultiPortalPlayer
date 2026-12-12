# -*- coding: utf-8 -*-
"""
محلل قوائم M3U / M3U8 (m3u_parser).

يستخرج من القائمة: الروابط، الأسماء، **المجموعات** (`group-title`/`#EXTGRP`)،
**الشعارات** (`tvg-logo`/`logo`)، خصائص `tvg-*`، خيارات `#EXTVLCOPT`،
ترويسات `#EXTHTTP`، خصائص `#KODIPROP`، وبيانات ترويسة `#EXTM3U`
(مثل `url-tvg`/`x-tvg-url` لمصدر EPG)، ويدعم قوائم HLS
(`#EXT-X-STREAM-INF` master، و`#EXT-X-TARGETDURATION` media).

يقرأ النص مباشرة، من ملف محلي، أو من رابط (urllib بمهلة محددة — بلا تبعيات).
لا يحجب الواجهة؛ التشغيل داخل خيوط منفصلة يتم في طبقة المشغل (مرحلة لاحقة).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    from .models import Source, SourceType
    from .redact import read_file_limited, read_limited, validate_http_url
except ImportError:  # pragma: no cover
    from models import Source, SourceType  # type: ignore
    from redact import read_file_limited, read_limited, validate_http_url  # type: ignore

__all__ = [
    "M3UEntry", "M3UPlaylist", "HLSVariant", "M3UKind",
    "parse_m3u", "parse_m3u_file", "load_m3u", "to_sources",
    "parse_extinf", "parse_attributes", "MAX_M3U_BYTES",
]

MAX_M3U_BYTES = 64 * 1024 * 1024

_ATTR_RE = re.compile(r'([A-Za-z0-9_\-]+)\s*=\s*("(?:[^"]*)"|\'(?:[^\']*)\'|[^\s,]+)')
_DURATION_RE = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)\s*")
_KNOWN_LOGO_KEYS = ("tvg-logo", "logo", "tvg_logo", "logo-url", "icon")
_KNOWN_ID_KEYS = ("tvg-id", "tvg_id", "channel-id", "channel_id", "id")
_KNOWN_NAME_KEYS = ("tvg-name", "tvg_name", "name", "title")
_GROUP_KEYS = ("group-title", "group_title", "group", "tvg-group", "category")


class M3UKind:
    CHANNELS = "channels"      # قائمة قنوات عادية
    HLS_MASTER = "hls-master"  # HLS master playlist (EXT-X-STREAM-INF)
    HLS_MEDIA = "hls-media"    # HLS media playlist (مقاطع .ts...)


@dataclass
class M3UEntry:
    """عنصر واحد في قائمة M3U (قناة/فيلم/حلقة/متغيّر)."""

    name: str
    url: str
    duration: float = -1.0
    group: Optional[str] = None
    logo: Optional[str] = None
    tvg_id: Optional[str] = None
    tvg_name: Optional[str] = None
    tvg_shift: Optional[str] = None
    tvg_language: Optional[str] = None
    tvg_country: Optional[str] = None
    channel_number: Optional[str] = None
    radio: bool = False
    catchup: Optional[str] = None
    catchup_source: Optional[str] = None
    catchup_days: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)      # EXTVLCOPT/EXTHTTP
    kodi_props: Dict[str, str] = field(default_factory=dict)   # KODIPROP
    extra_attrs: Dict[str, str] = field(default_factory=dict)  # بقية الخصائص
    order: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class HLSVariant:
    """متغيّر HLS من `#EXT-X-STREAM-INF`."""

    url: str
    bandwidth: Optional[int] = None
    resolution: Optional[str] = None
    codecs: Optional[str] = None
    frame_rate: Optional[float] = None
    audio: Optional[str] = None
    video: Optional[str] = None
    name: Optional[str] = None
    attrs: Dict[str, str] = field(default_factory=dict)


@dataclass
class M3UPlaylist:
    """نتيجة تحليل قائمة M3U كاملة."""

    entries: List[M3UEntry] = field(default_factory=list)
    header_attrs: Dict[str, str] = field(default_factory=dict)   # خصائص سطر #EXTM3U
    epg_urls: List[str] = field(default_factory=list)
    groups: List[str] = field(default_factory=list)              # مجموعات فريدة بالترتيب
    kind: str = M3UKind.CHANNELS
    variants: List[HLSVariant] = field(default_factory=list)     # لـ HLS master
    raw_header: Optional[str] = None

    @property
    def count(self) -> int:
        return len(self.entries)

    def groups_map(self) -> Dict[str, List[M3UEntry]]:
        """تجميع العناصر حسب المجموعة."""
        out: Dict[str, List[M3UEntry]] = {}
        for e in self.entries:
            out.setdefault(e.group or "", []).append(e)
        return out


# ---------------------------------------------------------------------------
# أدوات تحليل
# ---------------------------------------------------------------------------

def parse_attributes(text: str) -> Dict[str, str]:
    """استخراج خصائص `key="value"` / `key=value` من نص."""
    attrs: Dict[str, str] = {}
    for match in _ATTR_RE.finditer(text or ""):
        key = match.group(1)
        value = match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        attrs[key] = value
    return attrs


def _split_extinf(content: str) -> Tuple[str, str]:
    """فصل الجزء قبل الفاصلة (المدة+الخصائص) عن العنوان بعد الفاصلة (خارج الاقتباسات)."""
    in_quote: Optional[str] = None
    for i, ch in enumerate(content):
        if ch in ('"', "'"):
            if in_quote == ch:
                in_quote = None
            elif in_quote is None:
                in_quote = ch
        elif ch == "," and in_quote is None:
            return content[:i], content[i + 1:]
    return content, ""


def parse_extinf(line: str) -> Tuple[float, Dict[str, str], str]:
    """
    تحليل سطر `#EXTINF` → (duration, attrs, title).
    """
    content = line[len("#EXTINF:"):].strip()
    head, title = _split_extinf(content)
    duration = -1.0
    match = _DURATION_RE.match(head)
    attrs_text = head
    if match:
        try:
            duration = float(match.group(1).replace(",", "."))
        except ValueError:
            duration = -1.0
        attrs_text = head[match.end():]
    attrs = parse_attributes(attrs_text)
    title = title.strip()
    return duration, attrs, title


def _get_attr(attrs: Dict[str, str], keys, default: Optional[str] = None) -> Optional[str]:
    for key in keys:
        if key in attrs and attrs[key] != "":
            return attrs[key]
    # حاول المطابقة غير الحساسة لحالة الأحرف
    lower = {k.lower(): v for k, v in attrs.items()}
    for key in keys:
        if key.lower() in lower and lower[key.lower()] != "":
            return lower[key.lower()]
    return default


def _is_truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _strip_header_key(key: str) -> str:
    return key.strip()


# ---------------------------------------------------------------------------
# المحلل الرئيسي
# ---------------------------------------------------------------------------

def parse_m3u(text: str) -> M3UPlaylist:
    """تحليل محتوى قائمة M3U/M3U8 كاملاً."""
    if text is None:
        return M3UPlaylist()
    text = text.lstrip("\ufeff")
    # توحيد نهايات الأسطر
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    header_attrs: Dict[str, str] = {}
    raw_header: Optional[str] = None
    epg_urls: List[str] = []

    # كشف النوع أولاً بمسح الترويسات
    upper_all = "\n".join(lines).upper()
    has_stream_inf = "#EXT-X-STREAM-INF" in upper_all
    has_target_duration = "#EXT-X-TARGETDURATION" in upper_all
    has_media_seq = "#EXT-X-MEDIA-SEQUENCE" in upper_all
    has_endlist = "#EXT-X-ENDLIST" in upper_all
    has_extinf = "#EXTINF" in upper_all

    if has_target_duration or has_media_seq or (has_endlist and not has_stream_inf):
        kind = M3UKind.HLS_MEDIA
    elif has_stream_inf:
        kind = M3UKind.HLS_MASTER
    else:
        kind = M3UKind.CHANNELS

    playlist = M3UPlaylist(kind=kind)

    # ترويسة EXTM3U
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.upper().startswith("#EXTM3U"):
            raw_header = s
            rest = s[len("#EXTM3U"):].strip()
            header_attrs = parse_attributes(rest)
            break
        if s.startswith("#"):
            continue
        break

    playlist.header_attrs = header_attrs
    playlist.raw_header = raw_header

    # مصادر EPG من الترويسة
    for key in ("url-tvg", "x-tvg-url", "tvg-url", "tvg-urls", "epg-url", "url_tvg", "x_tvg_url"):
        val = _get_attr(header_attrs, (key,))
        if val:
            for piece in val.split(","):
                piece = piece.strip()
                if piece and piece not in epg_urls:
                    epg_urls.append(piece)
    playlist.epg_urls = epg_urls

    if kind == M3UKind.HLS_MEDIA:
        return playlist

    # ---- المسح الرئيسي ----
    entries: List[M3UEntry] = []
    variants: List[HLSVariant] = []
    groups: List[str] = []

    pending_attrs: Dict[str, str] = {}
    pending_title: Optional[str] = None
    pending_duration: float = -1.0
    pending_group: Optional[str] = None
    pending_headers: Dict[str, str] = {}
    pending_kodi: Dict[str, str] = {}
    pending_variant: Optional[Dict[str, Any]] = None
    extgrp_next: Optional[str] = None
    have_pending_extinf = False
    order = 0

    def reset_pending() -> None:
        nonlocal pending_attrs, pending_title, pending_duration, pending_group
        nonlocal pending_headers, pending_kodi, pending_variant, have_pending_extinf
        pending_attrs = {}
        pending_title = None
        pending_duration = -1.0
        pending_group = None
        pending_headers = {}
        pending_kodi = {}
        pending_variant = None
        have_pending_extinf = False

    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.upper().startswith("#EXTM3U"):
            continue

        if s.startswith("#"):
            upper = s.upper()
            if upper.startswith("#EXTINF:"):
                duration, attrs, title = parse_extinf(s)
                pending_duration = duration
                pending_attrs = attrs
                pending_title = title
                have_pending_extinf = True
                # مجموعة صريحة في الخصائص تتغلّب على EXTGRP
                g = _get_attr(attrs, _GROUP_KEYS)
                pending_group = g if g else None
            elif upper.startswith("#EXTGRP:"):
                # EXTGRP يُطبَّق على العنصر التالي فقط (group-title الصريح يتغلّب)
                extgrp_next = s[len("#EXTGRP:"):].strip() or None
                if have_pending_extinf and not _get_attr(pending_attrs, _GROUP_KEYS):
                    pending_group = extgrp_next
            elif upper.startswith("#EXTVLCOPT:"):
                opt = s[len("#EXTVLCOPT:"):].strip()
                if "=" in opt:
                    k, v = opt.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    lk = k.lower()
                    if lk in ("http-user-agent", "user-agent", "useragent"):
                        pending_headers["User-Agent"] = v
                    elif lk in ("http-referrer", "http-referer", "referer", "referrer"):
                        pending_headers["Referer"] = v
                    elif lk in ("http-header", "header"):
                        if ":" in v:
                            hk, hv = v.split(":", 1)
                            pending_headers[_strip_header_key(hk)] = hv.strip()
                        pending_headers[k] = v
                    else:
                        pending_kodi[k] = v
                else:
                    pending_kodi[opt] = ""
            elif upper.startswith("#EXTHTTP:"):
                payload = s[len("#EXTHTTP:"):].strip()
                try:
                    obj = json.loads(payload)
                    if isinstance(obj, dict):
                        for hk, hv in obj.items():
                            pending_headers[str(hk)] = str(hv)
                except (ValueError, TypeError):
                    pass
            elif upper.startswith("#KODIPROP:"):
                kp = s[len("#KODIPROP:"):].strip()
                if "=" in kp:
                    k, v = kp.split("=", 1)
                    pending_kodi[k.strip()] = v.strip()
                else:
                    pending_kodi[kp] = ""
                # ترويسات البث داخل KODIPROP
                if "stream_headers" in kp or "stream-headers" in kp:
                    _extract_kodi_headers(kp, pending_headers)
            elif upper.startswith("#EXT-X-STREAM-INF:"):
                attrs = parse_attributes(s[len("#EXT-X-STREAM-INF:"):].strip())
                pending_variant = {"attrs": attrs}
            elif upper.startswith("#EXT-X-MEDIA:"):
                # بث صوتي/فيديو إضافي — نحفظه كمتغيّر إن وُجد URI
                attrs = parse_attributes(s[len("#EXT-X-MEDIA:"):].strip())
                uri = attrs.get("URI") or attrs.get("uri")
                if uri:
                    variants.append(_variant_from_attrs(attrs, uri))
            # بقية التعليقات/الترويسات الأخرى تُتجاهل
            continue

        # سطر رابط (URL)
        url = s.strip().strip('"').strip("'")
        if not url:
            continue

        if pending_variant is not None and kind == M3UKind.HLS_MASTER:
            attrs = pending_variant.get("attrs", {})
            variants.append(_variant_from_attrs(attrs, url))
            reset_pending()
            continue

        # عنصر قناة
        attrs = pending_attrs
        name = (
            (pending_title or "").strip()
            or _get_attr(attrs, _KNOWN_NAME_KEYS, "")
            or "Unknown"
        )
        group = pending_group or _get_attr(attrs, _GROUP_KEYS) or extgrp_next
        logo = _get_attr(attrs, _KNOWN_LOGO_KEYS)
        tvg_id = _get_attr(attrs, _KNOWN_ID_KEYS)
        tvg_name = _get_attr(attrs, _KNOWN_NAME_KEYS)

        known = set(_KNOWN_LOGO_KEYS) | set(_KNOWN_ID_KEYS) | set(_KNOWN_NAME_KEYS) | set(_GROUP_KEYS)
        known |= {"tvg-shift", "tvg_shift", "tvg-language", "tvg-lang", "tvg-country",
                  "tvg-chno", "channel-number", "channel_number", "radio", "catchup",
                  "catchup-source", "catchup-days", "catchup_source", "catchup_days"}
        extra_attrs = {k: v for k, v in attrs.items() if k.lower() not in {x.lower() for x in known}}

        entry = M3UEntry(
            name=name,
            url=url,
            duration=pending_duration,
            group=group,
            logo=logo,
            tvg_id=tvg_id,
            tvg_name=tvg_name,
            tvg_shift=_get_attr(attrs, ("tvg-shift", "tvg_shift")),
            tvg_language=_get_attr(attrs, ("tvg-language", "tvg-lang", "tvg_language")),
            tvg_country=_get_attr(attrs, ("tvg-country", "tvg_country")),
            channel_number=_get_attr(attrs, ("tvg-chno", "channel-number", "channel_number")),
            radio=_is_truthy(_get_attr(attrs, ("radio",))),
            catchup=_get_attr(attrs, ("catchup",)),
            catchup_source=_get_attr(attrs, ("catchup-source", "catchup_source")),
            catchup_days=_get_attr(attrs, ("catchup-days", "catchup_days")),
            headers=dict(pending_headers),
            kodi_props=dict(pending_kodi),
            extra_attrs=extra_attrs,
            order=order,
        )
        order += 1
        entries.append(entry)
        if group and group not in groups:
            groups.append(group)
        extgrp_next = None
        reset_pending()

    playlist.entries = entries
    playlist.variants = variants
    playlist.groups = groups
    return playlist


def _extract_kodi_headers(kp: str, headers: Dict[str, str]) -> None:
    """استخراج ترويسات البث من KODIPROP (stream_headers=a=b&c=d)."""
    if "=" not in kp:
        return
    _, payload = kp.split("=", 1)
    payload = payload.strip()
    for part in re.split(r"[&|;]", payload):
        if "=" in part:
            k, v = part.split("=", 1)
            headers[k.strip()] = v.strip()


def _variant_from_attrs(attrs: Dict[str, str], url: str) -> HLSVariant:
    def _int(v: Optional[str]) -> Optional[int]:
        try:
            return int(float(v)) if v is not None else None
        except (TypeError, ValueError):
            return None

    def _float(v: Optional[str]) -> Optional[float]:
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    bandwidth = _int(attrs.get("BANDWIDTH") or attrs.get("bandwidth") or attrs.get("AVERAGE-BANDWIDTH"))
    return HLSVariant(
        url=url,
        bandwidth=bandwidth,
        resolution=attrs.get("RESOLUTION") or attrs.get("resolution"),
        codecs=attrs.get("CODECS") or attrs.get("codecs"),
        frame_rate=_float(attrs.get("FRAME-RATE") or attrs.get("frame-rate")),
        audio=attrs.get("AUDIO") or attrs.get("audio"),
        video=attrs.get("VIDEO") or attrs.get("video"),
        name=attrs.get("NAME") or attrs.get("name"),
        attrs=dict(attrs),
    )


# ---------------------------------------------------------------------------
# القراءة من ملف / رابط
# ---------------------------------------------------------------------------

def parse_m3u_file(path: Union[str, os.PathLike], encoding: str = "utf-8-sig") -> M3UPlaylist:
    """قراءة ملف M3U/M3U8 محلي (بحد 64MB) وتحليله."""
    raw = read_file_limited(os.fspath(path), MAX_M3U_BYTES)
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return parse_m3u(text)


def load_m3u(url_or_path: str, timeout: float = 15.0, user_agent: Optional[str] = None) -> M3UPlaylist:
    """
    تحميل قائمة M3U من ملف محلي أو رابط http(s) ثم تحليلها.

    الجلب الشبكي http/https فقط وبحد 64MB؛ أي مخطط آخر يُرفض.
    الطلبات الشبكية هنا متزامنة؛ على Enigma2 استدعِها من خيط منفصل.
    """
    target = url_or_path.strip()
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", target):
        import urllib.request

        url = validate_http_url(target)
        req = urllib.request.Request(url)
        req.add_header("User-Agent", user_agent or "MultiPortalPlayer/1.0")
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - مخطط مُتحقق منه
            raw = read_limited(resp, MAX_M3U_BYTES)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        return parse_m3u(text)
    return parse_m3u_file(target)


# ---------------------------------------------------------------------------
# التحويل إلى النموذج الموحّد
# ---------------------------------------------------------------------------

def to_sources(playlist: M3UPlaylist, source_name: Optional[str] = None,
               source_id: Optional[str] = None) -> List[Source]:
    """تحويل عناصر قائمة M3U إلى قائمة `Source` موحّدة."""
    out: List[Source] = []
    name_base = source_name or "M3U"
    for e in playlist.entries:
        out.append(Source(
            name=e.name,
            type=SourceType.M3U,
            url=e.url,
            epg_url=(playlist.epg_urls[0] if playlist.epg_urls else None),
            extra={
                "group": e.group,
                "logo": e.logo,
                "tvg_id": e.tvg_id,
                "tvg_name": e.tvg_name,
                "source_name": name_base,
                "source_id": source_id,
                "headers": e.headers,
                "kodi_props": e.kodi_props,
                "duration": e.duration,
                "radio": e.radio,
            },
        ))
    return out
