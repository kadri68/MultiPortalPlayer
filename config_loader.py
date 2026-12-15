# -*- coding: utf-8 -*-
"""
قراءة وتوحيد مصادر البث (config_loader).

يقرأ المصادر من ملفات **JSON** و**TXT** (ويقبل نصاً مباشراً) ويحوّلها إلى
قائمة من `Source` الموحّد. يدعم:

* JSON: قائمة `[...]`، أو `{"sources": [...]}`، أو `{"portals": [...]}`، أو كائن مصدر واحد.
* أسماء حقول بديلة شائعة (portal/server/host/url، mac، token، profile، username، password، epg، ...).
* TXT: كل سطر = مصدر. أشكال:
    - رابط مجرّد: `http://portal.example/c` أو `http://x/list.m3u8` أو `/path/list.m3u`
    - `name | url`
    - `name | type | url | mac | token | profile | username | password | epg_url`
      (الحقول الفارغة تحفظ مواضعها: `name | xtream | url | | | | user | pass`)
    - `type | url | mac` (بدون اسم)
    - حساب Xtream: `host|username|password` (يُضاف `http://` إن غاب المخطط)،
      أو رابط `get.php`/`player_api.php` مع `username`/`password` في الاستعلام
    - بوابة Stalker: `portal|MAC` أو `MAC|portal`
    - أزواج `key=value` مفصولة بفواصل/مسافات: `name=Foo portal=http://x mac=00:1A:79:.. type=stalker`
    - التعليقات تبدأ بـ `#` أو `;` أو `//`، والأسطر الفارغة تُتجاهل.
* اكتشاف نوع المصدر تلقائياً عند غياب `type`.
* كشف محتوى M3U داخل ملف TXT (`#EXTM3U`/`#EXTINF`) وتحويله لمصدر `m3u`.
* تطبيع عناوين MAC، ومعالجة BOM وترميز UTF-8.

لا توجد تبعيات خارجية؛ متوافق مع Python 3.8+.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from urllib.parse import parse_qsl, unquote_plus, urlsplit

try:  # الاستيراد كحزمة (Enigma2) أو كوحدة مستقلة
    from .models import Source, SourceType, _SOURCE_KEY_ALIASES, is_valid_mac, normalize_mac
    from .redact import read_file_limited
except ImportError:  # pragma: no cover
    from models import Source, SourceType, _SOURCE_KEY_ALIASES, is_valid_mac, normalize_mac  # type: ignore
    from redact import read_file_limited  # type: ignore

__all__ = [
    "load_sources",
    "load_sources_from_json",
    "load_sources_from_txt",
    "load_all_sources",
    "parse_json_sources",
    "parse_txt_sources",
    "parse_source_line",
    "source_from_dict",
    "detect_source_type",
    "looks_like_url",
    "looks_like_m3u",
    "JSON_EXTENSIONS",
    "TXT_EXTENSIONS",
    "M3U_EXTENSIONS",
    "MAX_CONFIG_FILE_BYTES",
    "parse_xtream_api_url",
    "deduplicate_sources",
]

MAX_CONFIG_FILE_BYTES = 10 * 1024 * 1024

JSON_EXTENSIONS = (".json",)
TXT_EXTENSIONS = (".txt", ".list", ".src", ".cfg", ".conf")
M3U_EXTENSIONS = (".m3u", ".m3u8")

_URL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://")
_STREAM_SCHEME_RE = re.compile(r"^(rtsp|rtmp|rtmps|rtsps|udp|rtp|mms|mmsh|rts|http|https|file)://", re.IGNORECASE)
_KV_RE = re.compile(r'([A-Za-z0-9_\-]+)\s*=\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|[^\s,;]+)')
_MAC_LIKE_RE = re.compile(r"^([0-9A-Fa-f]{2}[:\-.]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")

# رموز تعني النوع عندما تكون حقلاً مستقلاً
_TYPE_TOKENS = {
    "stalker", "ministra", "portal", "mag", "stalker_portal", "ministra_portal",
    "xtream", "xtream_codes", "xtreamcodes", "xcodes", "xcode", "xtream_api",
    "m3u", "m3u8", "m3u_playlist", "playlist", "iptv",
    "unknown", "auto",
}

# حقول key=value المعروفة (مع الأسماء البديلة) عند التحليل من TXT
_KV_KEYS = set(_SOURCE_KEY_ALIASES.keys()) | {"disabled"}

_KV_ALIAS_TO_CANON = dict(_SOURCE_KEY_ALIASES)


_XTREAM_API_PATHS = ("get.php", "player_api.php")
_HOST_LIKE_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}"
    r"(?::\d{1,5})?(?:/[^\s]*)?$"
    r"|^(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?:/[^\s]*)?$"
    r"|^localhost(?::\d{1,5})?(?:/[^\s]*)?$",
    re.IGNORECASE,
)


def _is_host_like(text: Optional[str]) -> bool:
    """مضيف بلا مخطط مثل example.com:8080 أو 1.2.3.4:8080/c (بلا مسافات)."""
    if not text:
        return False
    value = str(text).strip()
    return bool(value) and " " not in value and bool(_HOST_LIKE_RE.match(value))


def parse_xtream_api_url(url: Optional[str]) -> Optional[Dict[str, str]]:
    """
    اكتشاف رابط Xtream من نوع get.php/player_api.php مع username/password.

    يُعاد {server, username, password} حيث server هو الأصل + أي بادئة مسار
    قبل get.php، أو None إن لم يكن الرابط بهذه الصيغة.
    """
    if not url or not isinstance(url, str):
        return None
    text = url.strip().strip("\"'")
    if _is_host_like(text.split("?", 1)[0]):
        text = "http://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    path = parts.path or ""
    leaf = path.rstrip("/").rsplit("/", 1)[-1].lower()
    if leaf not in _XTREAM_API_PATHS:
        return None
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    username = query.get("username") or query.get("user") or query.get("login")
    password = query.get("password") or query.get("pass") or query.get("pwd")
    if not username or not password:
        return None
    prefix = path[: len(path) - len(leaf)].rstrip("/")
    server = "%s://%s%s" % (parts.scheme.lower(), parts.netloc, prefix)
    return {
        "server": server,
        "username": unquote_plus(str(username)),
        "password": unquote_plus(str(password)),
    }


def _ensure_http_scheme(url: Optional[str]) -> Optional[str]:
    """إضافة http:// لمضيف بلا مخطط؛ المسارات المحلية والروابط الكاملة كما هي."""
    if not url:
        return url
    text = str(url).strip()
    if _URL_SCHEME_RE.match(text) or text.startswith(("/", "~", ".")):
        return text
    if re.match(r"^[a-zA-Z]:[\\/]", text):
        return text
    if _is_host_like(text):
        return "http://" + text
    return text


# ---------------------------------------------------------------------------
# كشف الأنواع
# ---------------------------------------------------------------------------

def looks_like_url(text: str) -> bool:
    """هل النص يبدو رابطاً (scheme://...) أو مساراً لملف M3U؟"""
    if not text:
        return False
    text = text.strip().strip('"').strip("'")
    if _URL_SCHEME_RE.match(text):
        return True
    low = text.lower().split("#", 1)[0].split("?", 1)[0].strip()
    if low.endswith(M3U_EXTENSIONS):
        return True
    if text.startswith(("/", "~")) or re.match(r"^[a-zA-Z]:[\\/]", text):
        return True
    if text.lower().startswith("file:"):
        return True
    return False


def looks_like_m3u(text: str) -> bool:
    """هل النص محتوى قائمة M3U (وليس رابطاً/مساراً)?"""
    if not text:
        return False
    head = text.lstrip("\ufeff").lstrip()
    first_lines = "\n".join(head.splitlines()[:5]).lower()
    return "#extm3u" in first_lines or "#extinf" in first_lines


def _is_m3u_url(url: Optional[str]) -> bool:
    if not url:
        return False
    low = url.strip().lower().split("#", 1)[0].split("?", 1)[0].strip()
    return low.endswith(M3U_EXTENSIONS)


def _is_type_token(text: str) -> bool:
    if not text:
        return False
    norm = text.strip().lower().replace("-", "_").replace(" ", "_")
    return norm in _TYPE_TOKENS


def _is_mac_like(text: str) -> bool:
    return bool(text) and bool(_MAC_LIKE_RE.match(text.strip()))


def detect_source_type(data: Dict[str, Any], url: Optional[str] = None) -> SourceType:
    """اكتشاف نوع المصدر من الحقول المتاحة عند غياب `type` صريح."""
    explicit = data.get("type") or data.get("kind") or data.get("source_type") or data.get("provider")
    if explicit:
        st = SourceType.from_value(explicit)
        if st is not SourceType.UNKNOWN:
            return st

    url = url if url is not None else (
        data.get("url") or data.get("portal") or data.get("server") or data.get("host") or data.get("m3u_url")
    )
    if isinstance(url, str) and parse_xtream_api_url(url):
        return SourceType.XTREAM
    mac = data.get("mac") or data.get("mac_address")
    username = data.get("username") or data.get("user") or data.get("login")
    password = data.get("password") or data.get("pass") or data.get("pwd")

    # M3U إن كان الرابط قائمة
    if _is_m3u_url(url if isinstance(url, str) else None):
        return SourceType.M3U
    # Xtream إن توفّرت بيانات الدخول
    if username and password:
        return SourceType.XTREAM
    # Stalker إن وُجد MAC أو token/profile مع بوابة
    if mac or data.get("token") or data.get("profile"):
        return SourceType.STALKER
    # رابط مجرّد غير M3U → بوابة Stalker محتملة
    if isinstance(url, str) and _STREAM_SCHEME_RE.match(url.strip()) and not _is_m3u_url(url):
        return SourceType.STALKER
    return SourceType.UNKNOWN


# ---------------------------------------------------------------------------
# بناء Source
# ---------------------------------------------------------------------------

def source_from_dict(data: Dict[str, Any]) -> Source:
    """بناء `Source` من قاموس، مع اكتشاف النوع إن لم يُحدَّد.

    رابط get.php/player_api.php مع username/password يُفكك إلى خادم Xtream
    + بيانات دخول (لا يُعامل كقائمة M3U)، والمضيف بلا مخطط يُضاف له http://.
    """
    data = dict(data or {})
    # الرابط قد يأتي بأي اسم بديل
    raw_url = None
    url_key = None
    for key in ("url", "portal", "portal_url", "server", "host", "server_url",
                "base_url", "m3u_url", "m3u", "playlist_url", "playlist", "link"):
        if data.get(key):
            raw_url = data[key]
            url_key = key
            break
    explicit_type = SourceType.from_value(
        data.get("type") or data.get("kind") or data.get("source_type") or data.get("provider"))
    xtream = parse_xtream_api_url(raw_url) if isinstance(raw_url, str) else None
    if xtream and explicit_type in (SourceType.UNKNOWN, SourceType.M3U, SourceType.XTREAM):
        if url_key:
            data[url_key] = xtream["server"]
        data["url"] = xtream["server"]
        if not (data.get("username") or data.get("user") or data.get("login")):
            data["username"] = xtream["username"]
        if not (data.get("password") or data.get("pass") or data.get("pwd")):
            data["password"] = xtream["password"]
        data["type"] = SourceType.XTREAM.value
    elif isinstance(raw_url, str):
        ensured = _ensure_http_scheme(raw_url)
        if ensured != raw_url and url_key:
            data[url_key] = ensured
    src = Source.from_dict(data)
    if src.type is SourceType.UNKNOWN:
        src.type = detect_source_type(data, src.url)
    return src


def _source_from_url(url: str, name: Optional[str] = None, stype: Optional[str] = None) -> Source:
    url = url.strip().strip('"').strip("'").strip()
    xtream = parse_xtream_api_url(url)
    if xtream and SourceType.from_value(stype) in (SourceType.UNKNOWN, SourceType.M3U, SourceType.XTREAM):
        return source_from_dict({
            "name": name or _name_from_url(xtream["server"]),
            "type": SourceType.XTREAM.value,
            "url": xtream["server"],
            "username": xtream["username"],
            "password": xtream["password"],
        })
    url = _ensure_http_scheme(url) or url
    inferred = SourceType.from_value(stype) if stype else SourceType.UNKNOWN
    if inferred is SourceType.UNKNOWN:
        if _is_m3u_url(url):
            inferred = SourceType.M3U
        elif _STREAM_SCHEME_RE.match(url):
            inferred = SourceType.STALKER
        elif url.lower().endswith(".json"):
            inferred = SourceType.UNKNOWN
        else:
            inferred = SourceType.STALKER
    if not name:
        name = _name_from_url(url)
    return Source(name=name, type=inferred, url=url)


def _name_from_url(url: str) -> str:
    match = re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://([^/]+)", url)
    if match:
        return match.group(1)
    base = url.rstrip("/\\").split("/")[-1].split("\\")[-1]
    base = re.sub(r"\.(m3u8?|json|txt)$", "", base, flags=re.IGNORECASE)
    return base or url


# ---------------------------------------------------------------------------
# تحليل TXT
# ---------------------------------------------------------------------------

def _split_top(line: str, seps: str) -> List[str]:
    """
    تقسيم على أحرف الفصل خارج الاقتباسات (single/double).

    الاقتباس يفتح فقط في بداية قيمة (بعد `=` أو فاصل أو بداية السطر) حتى
    لا تُفسَّر فاصلة علوية داخل كلمة مثل O'Brien كبداية اقتباس، والهروب
    `\\"` داخل الاقتباس لا يغلقه. القيم المقتبسة تحفظ المسافات و`#`
    والفواصل و`|` كما هي.
    """
    parts: List[str] = []
    buf: List[str] = []
    quote: Optional[str] = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(line):
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            prev = "".join(buf).rstrip()
            if not prev or prev[-1] in "=:([":
                quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch in seps:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _strip_inline_comment(line: str) -> str:
    """حذف تعليق آخر السطر ` #...` دون قطع `#` داخل اقتباس أو داخل رابط/قيمة بلا مسافة."""
    quote: Optional[str] = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            prev = line[:i].rstrip()
            if not prev or prev[-1] in "=:([":
                quote = ch
            i += 1
            continue
        if ch == "#" and i > 0 and line[i - 1] in " \t":
            return line[:i].rstrip()
        i += 1
    return line


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\'", "'")
    return value


def _apply_kv(key: str, value: str, result: Dict[str, Any]) -> None:
    key = key.strip().lower()
    if not key:
        return
    value = _unquote(value)
    canon = _KV_ALIAS_TO_CANON.get(key, key)
    if key == "disabled":
        result["enabled"] = not _truthy(value)
        return
    if canon in _KV_KEYS or key in _KV_KEYS:
        result[canon] = value


def _consume_space_pairs(seg: str, result: Dict[str, Any]) -> None:
    """أزواج key=value مفصولة بمسافات داخل مقطع واحد."""
    for match in _KV_RE.finditer(seg):
        _apply_kv(match.group(1), match.group(2), result)


def _parse_key_values(line: str) -> Dict[str, Any]:
    """
    استخراج أزواج key=value من سطر.

    يدعم: الفصل بفواصل/فواصل منقوطة (`name=My Portal, type=x`)، أو بمسافات
    (`name=X type=x`)، القيم المقتبسة (`name="My Portal"`)، والقيم بمسافات
    إن كان الفصل بفواصل.
    """
    result: Dict[str, Any] = {}
    segments = _split_top(line, ",;")
    if len(segments) > 1:
        # وضع الفصل بفواصل: قيمة قد تحتوي مسافات حتى الفاصل التالي
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            if "=" in seg:
                key, value = seg.split("=", 1)
                _apply_kv(key, value, result)
            else:
                _consume_space_pairs(seg, result)
    else:
        _consume_space_pairs(segments[0], result)
    return result


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y")


def _source_from_parts(parts: List[str]) -> Optional[Source]:
    """
    بناء مصدر من حقول مفصولة بـ `|`. الحقول الفارغة تحفظ مواضعها.

    أشكال مدعومة:
    * `name | type | url | mac | token | profile | username | password | epg_url`
    * `type | url | mac | ...` و`name | url | mac | token | ...`
    * حساب Xtream: `host|username|password` (و`name|host|username|password`
      عندما يكون المضيف بلا مسار بوابة)، و`xtream | url | username | password`
    * بوابة Stalker: `portal|MAC` و`MAC|portal`
    * حقول `key=value` داخل الـ pipe
    """
    fields = [_unquote(part.strip()) for part in parts]
    while fields and fields[-1] == "":
        fields.pop()
    if not fields or all(f == "" for f in fields):
        return None

    def build(data: Dict[str, Any]) -> Optional[Source]:
        clean = {k: v for k, v in data.items() if v not in (None, "")}
        if not clean.get("name") and not clean.get("url"):
            return None
        return source_from_dict(clean)

    def positional(name: Optional[str], stype: Optional[str], rest: List[str]) -> Optional[Source]:
        """rest = [url, mac, token, profile, username, password, epg_url] بمواضع ثابتة."""
        padded = list(rest) + [None] * max(0, 7 - len(rest))  # type: ignore[list-item]
        url, mac, token, profile, username, password, epg_url = padded[:7]
        return build({
            "name": name, "type": stype, "url": url, "mac": mac, "token": token,
            "profile": profile, "username": username, "password": password,
            "epg_url": epg_url,
        })

    # --- حقول key=value داخل pipe -------------------------------------
    kv_fields = []
    for f in fields:
        if f and "=" in f and not _STREAM_SCHEME_RE.match(f) \
                and not f.lower().startswith("file:") and not parse_xtream_api_url(f):
            found = _parse_key_values(f)
            if found:
                kv_fields.append((f, found))
    non_kv = [f for f in fields if f and f not in [k for k, _ in kv_fields]]
    if kv_fields and (len(kv_fields) >= 2 or len(non_kv) <= 1):
        kv_pairs: Dict[str, Any] = {}
        for _, found in kv_fields:
            kv_pairs.update(found)
        name = None
        url = None
        mac = None
        rest: List[str] = []
        for f in non_kv:
            if _is_mac_like(f) and mac is None:
                mac = f
            elif (looks_like_url(f) or _is_host_like(f)) and url is None:
                url = f
            elif name is None:
                name = f
            else:
                rest.append(f)
        data = dict(kv_pairs)
        for key, value in (("name", name), ("url", url), ("mac", mac)):
            if value is not None:
                data.setdefault(key, value)
        for key in ("token", "profile", "username", "password", "epg_url"):
            if rest:
                data.setdefault(key, rest.pop(0))
        return build(data)

    # --- portal|MAC و MAC|portal ---------------------------------------
    if len(fields) == 2 and all(fields):
        a, b = fields
        if _is_mac_like(a) and (looks_like_url(b) or _is_host_like(b)):
            return build({"type": "stalker", "url": b, "mac": a})
        if _is_mac_like(b) and (looks_like_url(a) or _is_host_like(a)):
            return build({"type": "stalker", "url": a, "mac": b})

    # --- host|username|password ----------------------------------------
    if len(fields) == 3 and all(fields) and not any(_is_type_token(f) for f in fields):
        host, username, password = fields
        if ((looks_like_url(host) or _is_host_like(host))
                and not _is_mac_like(username) and not _is_mac_like(password)
                and not looks_like_url(username) and not looks_like_url(password)):
            return build({"type": "xtream", "url": host,
                          "username": username, "password": password})

    # --- ترتيب ثابت مع رمز نوع ------------------------------------------
    name: Optional[str] = None
    stype: Optional[str] = None
    rest: Optional[List[str]] = None
    if _is_type_token(fields[0]):
        stype, rest = fields[0], fields[1:]
    elif len(fields) >= 2 and _is_type_token(fields[1]):
        name, stype, rest = fields[0] or None, fields[1], fields[2:]
    if stype is not None and rest is not None:
        url = rest[0] if rest else None
        tail = rest[1:]
        if SourceType.from_value(stype) is SourceType.XTREAM and len(tail) in (2, 3) \
                and all(tail) and not _is_mac_like(tail[0]):
            # صيغة قصيرة: xtream | url | username | password [| epg]
            return build({"name": name, "type": stype, "url": url,
                          "username": tail[0], "password": tail[1],
                          "epg_url": tail[2] if len(tail) == 3 else None})
        return positional(name, stype, rest)

    # --- name|host|username|password (مضيف بلا مسار بوابة) ---------------
    if len(fields) == 4 and all(fields) and not _is_mac_like(fields[2]):
        host = fields[1]
        if looks_like_url(host) or _is_host_like(host):
            ensured = _ensure_http_scheme(host) or host
            path = urlsplit(ensured).path if _URL_SCHEME_RE.match(ensured) else ""
            if path in ("", "/"):
                return build({"name": fields[0], "type": "xtream", "url": host,
                              "username": fields[2], "password": fields[3]})

    # --- name | url | mac | token | profile | username | password | epg --
    if len(fields) >= 2 and not _is_mac_like(fields[0]) \
            and (looks_like_url(fields[1]) or _is_host_like(fields[1])):
        return positional(fields[0] or None, None, fields[1:])

    # --- url | mac | token | profile | username | password | epg --------
    if looks_like_url(fields[0]) or _is_host_like(fields[0]):
        return positional(None, None, fields)

    # --- MAC | portal | token | profile ---------------------------------
    if _is_mac_like(fields[0]) and len(fields) >= 2 \
            and (looks_like_url(fields[1]) or _is_host_like(fields[1])):
        tail = fields[2:] + [None] * max(0, 2 - len(fields[2:]))  # type: ignore[list-item]
        return build({"type": "stalker", "url": fields[1], "mac": fields[0],
                      "token": tail[0], "profile": tail[1]})

    # --- سقوط أخير: اكتشاف ذكي على الحقول غير الفارغة -------------------
    nonempty = [f for f in fields if f]
    mac = None
    url = None
    name = None
    rest = []
    for f in nonempty:
        if _is_mac_like(f) and mac is None:
            mac = f
        elif (looks_like_url(f) or _is_host_like(f)) and url is None:
            url = f
        elif name is None:
            name = f
        else:
            rest.append(f)
    data = {"name": name, "url": url, "mac": mac}
    for key in ("token", "profile", "username", "password", "epg_url"):
        if rest:
            data[key] = rest.pop(0)  # type: ignore[assignment]
    return build(data)  # type: ignore[arg-type]

def parse_source_line(line: str) -> Optional[Source]:
    """تحليل سطر واحد من ملف TXT إلى `Source` (أو None إن لم يكن صالحاً)."""
    if line is None:
        return None
    raw = line.strip().lstrip("\ufeff").strip()
    if not raw:
        return None
    # تعليقات
    if raw.startswith("#") or raw.startswith(";") or raw.startswith("//"):
        return None
    # سطور كود برمجي تسربت لملف الحسابات (مثل print(f"...")) ليست مصادر
    if raw.startswith(("print(", "import ", "from ", "def ", "class ",
                       "echo ", "wget ", "curl ", "opkg ", "python")):
        return None
    # تعليق آخر السطر ` #...` دون قطع # داخل اقتباس أو رابط
    raw = _strip_inline_comment(raw).strip()
    if not raw:
        return None

    # شكل pipe `name | type | url | ...`
    if "|" in raw:
        return _source_from_parts(_split_top(raw, "|"))

    # رابط Xtream get.php/player_api.php (حتى بلا مخطط) قبل أي تحليل آخر
    if parse_xtream_api_url(_unquote(raw)):
        return _source_from_url(_unquote(raw))

    low = raw.lower()
    starts_as_url = bool(_STREAM_SCHEME_RE.match(raw)) or low.startswith("file:")

    # شكل key=value (وليس رابطاً مجرّداً)
    if "=" in raw and not starts_as_url:
        pairs = _parse_key_values(raw)
        if pairs:
            # التقط اسماً حرفياً في البداية إن وُجد
            leading = raw.split("=", 1)[0].strip()
            if leading and _KV_ALIAS_TO_CANON.get(leading.lower()) is None and not _is_type_token(leading):
                # مثال: `My Portal name=x` نادر؛ نتجاهله
                pass
            return source_from_dict(pairs)

    # رابط مجرّد
    if starts_as_url or looks_like_url(raw):
        return _source_from_url(raw)

    # سطر مسار ملف M3U محلي بلا scheme
    if raw.lower().split("?", 1)[0].endswith(M3U_EXTENSIONS):
        return _source_from_url(raw)

    return None


def parse_txt_sources(text: str) -> List[Source]:
    """تحليل محتوى ملف TXT كاملاً إلى قائمة مصادر."""
    if text is None:
        return []
    text = text.lstrip("\ufeff")
    # ملف M3U؟ نُعيد مصدر m3u واحداً
    if looks_like_m3u(text):
        return []  # يتعامل معه المستدعي كملف M3U، وليس كقائمة مصادر
    sources: List[Source] = []
    for line in text.splitlines():
        src = parse_source_line(line)
        if src is not None:
            sources.append(src)
    return sources


# ---------------------------------------------------------------------------
# تحليل JSON
# ---------------------------------------------------------------------------

def parse_json_sources(text_or_obj: Union[str, Dict[str, Any], List[Any]]) -> List[Source]:
    """تحليل JSON إلى قائمة مصادر (قائمة، `{"sources":[...]}`، `{"portals":[...]}`، أو كائن واحد)."""
    if isinstance(text_or_obj, str):
        text_or_obj = text_or_obj.lstrip("\ufeff").strip()
        if not text_or_obj:
            return []
        obj: Any = json.loads(text_or_obj)
    else:
        obj = text_or_obj

    items: List[Any]
    if isinstance(obj, list):
        items = obj
    elif isinstance(obj, dict):
        if isinstance(obj.get("sources"), list):
            items = obj["sources"]
        elif isinstance(obj.get("portals"), list):
            items = obj["portals"]
        elif isinstance(obj.get("sources"), dict):
            items = [obj["sources"]]
        elif isinstance(obj.get("portals"), dict):
            items = [obj["portals"]]
        else:
            items = [obj]
    else:
        return []

    sources: List[Source] = []
    for item in items:
        if isinstance(item, str):
            # عنصر نصي داخل القائمة (رابط مجرّد)
            src = parse_source_line(item)
            if src is not None:
                sources.append(src)
            continue
        if not isinstance(item, dict):
            continue
        sources.append(source_from_dict(item))
    return sources


# ---------------------------------------------------------------------------
# تحميل من ملفات/مجلدات
# ---------------------------------------------------------------------------

def _read_text(path: str) -> str:
    """قراءة ملف إعدادات بحد 10MB، UTF-8 (مع BOM) وسقوط آمن لـ latin-1."""
    raw = read_file_limited(path, MAX_CONFIG_FILE_BYTES)
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def load_sources_from_json(path: Union[str, os.PathLike]) -> List[Source]:
    """تحميل مصادر من ملف JSON."""
    text = _read_text(os.fspath(path))
    return parse_json_sources(text)


def load_sources_from_txt(path: Union[str, os.PathLike], base_dir: Optional[str] = None) -> List[Source]:
    """
    تحميل مصادر من ملف TXT.

    إن كان الملف في الحقيقة قائمة M3U، يُعاد مصدر `m3u` واحد يشير إليه.
    """
    path_str = os.fspath(path)
    text = _read_text(path_str)
    if looks_like_m3u(text):
        return [Source(name=_name_from_url(path_str), type=SourceType.M3U, url=os.path.abspath(path_str))]
    sources = parse_txt_sources(text)
    # إن كان الامتداد .m3u لكن المحتوى سطور روابط فقط... نُبقي كما حُلّل
    if not sources and path_str.lower().endswith(M3U_EXTENSIONS):
        return [Source(name=_name_from_url(path_str), type=SourceType.M3U, url=os.path.abspath(path_str))]
    return sources


def load_sources(path: Union[str, os.PathLike]) -> List[Source]:
    """
    تحميل مصادر من ملف (JSON/TXT/M3U) أو من مجلد (دمج الملفات المدعومة).
    """
    p = os.fspath(path)
    if os.path.isdir(p):
        return load_all_sources(p)
    low = p.lower()
    if low.endswith(JSON_EXTENSIONS):
        return load_sources_from_json(p)
    if low.endswith(M3U_EXTENSIONS):
        # امتداد m3u → مصدر m3u دون قراءة القائمة كاملة (قد تتجاوز حد ملفات الإعدادات)
        return [Source(name=_name_from_url(p), type=SourceType.M3U, url=os.path.abspath(p))]
    return load_sources_from_txt(p)


def load_all_sources(directory: Union[str, os.PathLike],
                     recursive: bool = False,
                     deduplicate: bool = True) -> List[Source]:
    """فحص مجلد وتحميل كل ملفات المصادر المدعومة (JSON + TXT + M3U) ودمجها."""
    root = os.fspath(directory)
    sources: List[Source] = []
    if not os.path.isdir(root):
        return sources

    def _iter(dirpath: str) -> Iterable[str]:
        for entry in sorted(os.listdir(dirpath)):
            full = os.path.join(dirpath, entry)
            if os.path.isdir(full):
                if recursive:
                    for sub in _iter(full):
                        yield sub
            else:
                yield full

    for full in _iter(root):
        low = full.lower()
        try:
            if low.endswith(JSON_EXTENSIONS):
                sources.extend(load_sources_from_json(full))
            elif low.endswith(TXT_EXTENSIONS):
                sources.extend(load_sources_from_txt(full))
            elif low.endswith(M3U_EXTENSIONS):
                sources.append(Source(name=_name_from_url(full), type=SourceType.M3U, url=os.path.abspath(full)))
        except (ValueError, OSError):
            # ملف تالف/غير قابل للقراءة لا يوقف بقية المصادر
            continue

    if deduplicate:
        sources = deduplicate_sources(sources)
    return sources


def _canonical_source_url(src: Source) -> str:
    url = (src.url or "").strip()
    if src.type == SourceType.STALKER and url:
        if "://" not in url:
            url = "http://" + url
        low = url.lower()
        if low.endswith("/c/index.html"):
            url = url[: -len("/index.html")]
        elif low.endswith("/index.html"):
            url = url[: -len("/index.html")]
    return url.rstrip("/").lower()


def deduplicate_sources(sources: List[Source]) -> List[Source]:
    """إزالة التكرار بالمفتاح الفريد مع الحفاظ على الترتيب.

    بوابة Stalker ظهرت أيضاً كمصدر M3U بنفس الرابط (من قراءة سطر الهوست
    وحده) تُحذف نسخة M3U منها؛ القائمة الحقيقية (.m3u/.m3u8) تبقى.
    """
    stalker_urls = {_canonical_source_url(src) for src in sources
                    if src.type == SourceType.STALKER}
    # بوابات لها حسابات كاملة بـ MAC: نسخة البوابة وحدها بلا MAC
    # (من سطر عنوان القسم) ليست حساباً إضافياً.
    stalker_urls_with_mac = {_canonical_source_url(src) for src in sources
                             if src.type == SourceType.STALKER and src.mac}
    seen = set()
    out: List[Source] = []
    for src in sources:
        url_key = _canonical_source_url(src)
        if (src.type == SourceType.M3U and url_key in stalker_urls
                and not url_key.endswith((".m3u", ".m3u8"))):
            continue
        if (src.type == SourceType.STALKER and not src.mac
                and url_key in stalker_urls_with_mac):
            continue
        k = (
            src.type.value,
            url_key,
            (normalize_mac(src.mac) or (src.mac or "")).upper(),
            (src.username or "").lower(),
            src.password or "",
            src.token or "",
            src.profile or "",
        )
        if k in seen:
            # ادمج تاريخ الصلاحية المكتوب بجانب MAC إن وُجد في النسخة المكررة.
            hint = (getattr(src, "extra", None) or {}).get("expiry_hint")
            if hint:
                for kept in out:
                    kept_key = (
                        kept.type.value, _canonical_source_url(kept),
                        (normalize_mac(kept.mac) or (kept.mac or "")).upper(),
                        (kept.username or "").lower(), kept.password or "",
                        kept.token or "", kept.profile or "")
                    if kept_key == k and not (
                            getattr(kept, "extra", None) or {}).get(
                            "expiry_hint"):
                        kept.extra = dict(getattr(kept, "extra", None) or {})
                        kept.extra["expiry_hint"] = hint
            continue
        seen.add(k)
        out.append(src)
    return out
