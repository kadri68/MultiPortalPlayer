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
    - `type | url | mac` (بدون اسم)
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
from typing import Any, Dict, Iterable, List, Optional, Union

try:  # الاستيراد كحزمة (Enigma2) أو كوحدة مستقلة
    from .models import Source, SourceType, _SOURCE_KEY_ALIASES, is_valid_mac, normalize_mac
except ImportError:  # pragma: no cover
    from models import Source, SourceType, _SOURCE_KEY_ALIASES, is_valid_mac, normalize_mac  # type: ignore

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
]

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
    """بناء `Source` من قاموس، مع اكتشاف النوع إن لم يُحدَّد."""
    src = Source.from_dict(data)
    if src.type is SourceType.UNKNOWN:
        src.type = detect_source_type(data, src.url)
    return src


def _source_from_url(url: str, name: Optional[str] = None, stype: Optional[str] = None) -> Source:
    url = url.strip().strip('"').strip("'").strip()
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
    """تقسيم على أحرف الفصل خارج الاقتباسات (single/double)."""
    parts: List[str] = []
    buf: List[str] = []
    quote: Optional[str] = None
    for ch in line:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch in seps:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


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
    بناء مصدر من حقول مفصولة بـ `|`.

    الترتيب الثابت (بعد الاسم الاختياري):
    `name | type | url | mac | token | profile | username | password | epg_url`
    مع اكتشاف تلقائي: إن كان الحقل رمز نوع → نوع؛ إن كان MAC → mac؛
    إن كان رابطاً → url. الحقول الفارغة تُتجاهل.
    """
    fields = [p.strip().strip('"').strip("'") for p in parts]
    fields = [f for f in fields if f != ""]
    if not fields:
        return None

    name: Optional[str] = None
    stype: Optional[str] = None
    url: Optional[str] = None
    mac: Optional[str] = None
    token: Optional[str] = None
    profile: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    epg_url: Optional[str] = None

    positional: List[str] = []

    # key=value داخل الحقول؟
    kv_pairs: Dict[str, Any] = {}
    for f in fields:
        if "=" in f and not looks_like_url(f):
            found = _parse_key_values(f)
            if found:
                kv_pairs.update(found)

    if kv_pairs:
        # تحويل الحقول غير key=value كاسم/رابط إضافي
        for f in fields:
            if "=" in f and not looks_like_url(f) and _parse_key_values(f):
                continue
            positional.append(f)
    else:
        positional = list(fields)

    # اكتشاف ذكي على الحقول الموضعية
    rest: List[str] = []
    for f in positional:
        if _is_type_token(f) and stype is None and not _is_mac_like(f):
            stype = f
            continue
        if _is_mac_like(f) and mac is None:
            mac = f
            continue
        rest.append(f)

    # الاسم الأول إن لم يكن رابطاً/MAC/نوعاً
    if rest and not looks_like_url(rest[0]):
        name = rest.pop(0)
    # الاسم قد يكون رقماً... نتركه

    # أول حقل باقٍ يبدو رابطاً → url
    for i, f in enumerate(rest):
        if looks_like_url(f):
            url = f
            rest.pop(i)
            break
    # إن بقي أول حقل ولم يُستهلك ولم نلتقط url → اعتبره url
    if url is None and rest:
        url = rest.pop(0)

    # البقية بالترتيب الثابت
    if mac is None and rest:
        mac = rest.pop(0)
    if token is None and rest:
        token = rest.pop(0)
    if profile is None and rest:
        profile = rest.pop(0)
    if username is None and rest:
        username = rest.pop(0)
    if password is None and rest:
        password = rest.pop(0)
    if epg_url is None and rest:
        epg_url = rest.pop(0)

    data: Dict[str, Any] = dict(kv_pairs)
    data.setdefault("name", name)
    if stype and "type" not in data:
        data["type"] = stype
    # لا نستبدل قيم key=value الصريحة
    if url is not None:
        data.setdefault("url", url)
    if mac is not None:
        data.setdefault("mac", mac)
    if token is not None:
        data.setdefault("token", token)
    if profile is not None:
        data.setdefault("profile", profile)
    if username is not None:
        data.setdefault("username", username)
    if password is not None:
        data.setdefault("password", password)
    if epg_url is not None:
        data.setdefault("epg_url", epg_url)

    if data.get("name") in (None, "") and not data.get("url"):
        return None
    return source_from_dict(data)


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
    # 剥离行尾注释: ` #...` (المسافة قبل #؛ لا يُمس جزء #fragment داخل الرابط)
    raw = re.sub(r"\s+#.*$", "", raw).strip()
    if not raw:
        return None

    # شكل pipe `name | type | url | ...`
    if "|" in raw:
        return _source_from_parts(raw.split("|"))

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
    """قراءة ملف نصي بترميز UTF-8 (مع BOM) وسقوط آمن لـ latin-1."""
    with open(path, "rb") as fh:
        raw = fh.read()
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
        text = _read_text(p)
        if looks_like_m3u(text) or True:  # امتداد m3u → مصدر m3u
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


def deduplicate_sources(sources: List[Source]) -> List[Source]:
    """إزالة التكرار بالمفتاح الفريد مع الحفاظ على الترتيب."""
    seen = set()
    out: List[Source] = []
    for src in sources:
        k = (src.type.value, (src.url or "").rstrip("/").lower(), (src.mac or "").upper(), (src.username or "").lower())
        if k in seen:
            continue
        seen.add(k)
        out.append(src)
    return out
