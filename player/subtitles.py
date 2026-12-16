# -*- coding: utf-8 -*-
"""
الترجمة الاحترافية (player.subtitles).

* **تكامل SubDL:** `SubDLClient` يبحث عن الترجمات ويحمّلها عبر SubDL API
  (مفتاح API `api_key`، لغة، عنوان، سنة، موسم/حلقة، imdb/tmdb عند توفرها)،
  مع فك ضغط `.zip`، معالجة أخطاء + **مهلات** + retries + **خيوط**.
* **مدمجة + خارجية:** `SubtitleTrack` يدير الترجمة المدمجة (`EmbeddedSubtitle`)
  والملفات الخارجية (`SRT/VTT/ASS/SSA`) وربطها بالوسائط؛ استخراج المدمجة اختيارياً عبر ffmpeg إن توفّر.
* **تحويل الصيغ:** `ass_to_srt` / `convert_to_srt` (تنظيف وسوم ASS/SSA وتحويل التوقيت).
* **خصائص الترجمة:** `SubtitleSettings` (تفعيل/تعطيل، لغة، تأخير `delay_ms`/`sync_offset_seconds`،
  حجم الخط، اللون، الموضع، تفضيل المدمجة) + `apply_delay` لإزاحة توقيت SRT + `to_player_args` + حفظ/تحميل JSON.

لا توجد تبعيات خارجية؛ متوافق Python 3.8+. عند غياب الشبكة/ffmpeg يُرفَع خطأ واضح.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import threading
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

try:
    from ..providers.errors import NetworkError, ProviderError, ProviderTimeoutError
    from ..providers.http_client import request as http_request, run_async
    from ..redact import mask_secret, read_file_limited, redact_text, validate_http_url
except ImportError:  # pragma: no cover
    from providers.errors import NetworkError, ProviderError, ProviderTimeoutError  # type: ignore
    from providers.http_client import request as http_request, run_async  # type: ignore
    from redact import mask_secret, read_file_limited, redact_text, validate_http_url  # type: ignore

__all__ = [
    "SubtitleFormat", "SubtitleSource", "SubtitleTrack", "EmbeddedSubtitle", "SubtitleFile",
    "SubtitleSettings", "SubtitleColor", "SubtitlePosition",
    "SubtitleError", "SubDLError", "SubtitleFormatError", "SubtitleToolUnavailable",
    "SubDLClient", "SubDLResult", "DownloadedSubtitle", "SUBDL_DEFAULT_API_KEY",
    "load_subdl_api_key", "clean_film_title", "SubtitleSettingsStore",
    "detect_format", "parse_timestamp", "format_timestamp", "ms_to_srt",
    "ass_to_srt", "convert_to_srt", "clean_ass_text", "shift_srt", "apply_delay",
    "list_subtitle_files", "find_embedded", "collect_tracks",
    "ffprobe_subtitle_streams", "extract_embedded_subtitle",
]

# ---------------------------------------------------------------------------
# SubDL
# ---------------------------------------------------------------------------
# لا مفتاح افتراضي مدمج: وسيط صريح > SUBDL_API_KEY > الإعدادات > ملف TXT (subdl_key.txt)
SUBDL_DEFAULT_API_KEY = ""

# حدود تحميل الترجمة (حماية ذاكرة/قرص الجهاز من استجابات أو ZIP ضخمة)
MAX_SUBTITLE_DOWNLOAD_BYTES = 32 * 1024 * 1024
MAX_SUBTITLE_ZIP_MEMBERS = 100
MAX_SUBTITLE_FILE_BYTES = 10 * 1024 * 1024
MAX_SUBTITLE_UNPACKED_BYTES = 32 * 1024 * 1024
SUBDL_KEY_FILENAMES = ("subdl_key.txt", "subdl.txt", "api_key.txt")

_MISSING_KEY_MESSAGE = (
    "مفتاح SubDL غير مضبوط: ضع مفتاحك الخاص في ملف subdl_key.txt داخل مجلد بيانات "
    "الإضافة (سطر واحد بالمفتاح فقط، أو بصيغة SUBDL_API_KEY=المفتاح)، أو عيّن "
    "متغير البيئة SUBDL_API_KEY، أو حدّد مسار ملف المفتاح عبر SUBDL_API_KEY_FILE."
)

_PLACEHOLDER_KEYS = {
    "your_api_key", "your-api-key", "your_key", "api_key", "xxx", "xxxx",
    "placeholder", "changeme", "change_me",
}
_KEY_KV_RE = re.compile(
    r"^(?:export\s+)?(subdl_api_key|subdl_key|api_key|apikey|api-key|key)\s*[:=]\s*(.*)$",
    re.IGNORECASE,
)


def _clean_api_key(value: Any) -> str:
    """تنظيف قيمة مفتاح: اقتباس/تعليق لاحق/فواصل، ورفض القيم النائبة."""
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("\"", "'"):
        text = text[1:-1].strip()
    else:
        # تعليق لاحق مفصول بمسافة: KEY # comment
        text = re.split(r"\s+#", text, maxsplit=1)[0].strip()
        text = text.split()[0] if text.split() else ""
        text = text.strip("\"'").rstrip(",;")
    if not text or text.lower() in _PLACEHOLDER_KEYS:
        return ""
    if any(ch in text for ch in "<> \t"):
        return ""
    return text


def _parse_subdl_key_text(text: str) -> str:
    """استخراج المفتاح من محتوى TXT: سطر مجرد، أو SUBDL_API_KEY=...، أو api_key: ..."""
    for raw in str(text or "").lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        match = _KEY_KV_RE.match(line)
        if match:
            key = _clean_api_key(match.group(2))
            if key:
                return key
            continue
        if "=" in line or re.match(r"^[A-Za-z_][\w-]*\s*:", line):
            continue  # زوج key=value آخر غير متعلق بالمفتاح
        key = _clean_api_key(line)
        if key:
            return key
    return ""


def _read_subdl_key_file(path: str) -> str:
    try:
        if os.path.isdir(path):
            for name in SUBDL_KEY_FILENAMES:
                key = _read_subdl_key_file(os.path.join(path, name))
                if key:
                    return key
            return ""
        if not os.path.isfile(path):
            return ""
        raw = read_file_limited(path, 64 * 1024)
    except (OSError, ValueError):
        return ""
    return _parse_subdl_key_text(raw.decode("utf-8-sig", errors="replace"))


def load_subdl_api_key(path: Optional[Union[str, os.PathLike]] = None) -> str:
    """
    قراءة مفتاح SubDL من ملف TXT. الأولوية:

    مسار صريح ``path`` > متغير ``SUBDL_API_KEY_FILE`` > مجلد بيانات الإضافة
    (``storage.get_writable_data_dir``) بأسماء ``subdl_key.txt`` ثم
    ``subdl.txt`` ثم ``api_key.txt``. يُعاد ``""`` عند غياب أي مفتاح.
    الصيغ المدعومة: سطر مجرد، ``SUBDL_API_KEY=...``، ``api_key: ...``،
    تعليقات ``#`` وقيم مقتبسة.
    """
    candidates: List[str] = []
    if path:
        candidates.append(os.path.expanduser(os.fspath(path)))
    env_file = os.environ.get("SUBDL_API_KEY_FILE", "").strip()
    if env_file:
        candidates.append(os.path.expanduser(env_file))
    for candidate in candidates:
        key = _read_subdl_key_file(candidate)
        if key:
            return key
    try:  # استيراد كسول لتجنب دورات الاستيراد
        try:
            from ..storage import get_writable_data_dir
        except ImportError:  # pragma: no cover
            from storage import get_writable_data_dir  # type: ignore
        data_dir = get_writable_data_dir(create=False)
    except Exception:  # noqa: BLE001 - غياب مجلد البيانات يعني ببساطة لا مفتاح
        return ""
    for name in SUBDL_KEY_FILENAMES:
        key = _read_subdl_key_file(os.path.join(data_dir, name))
        if key:
            return key
    return ""


# ---------------------------------------------------------------------------
# أخطاء
# ---------------------------------------------------------------------------

class SubtitleError(Exception):
    pass


class SubDLError(SubtitleError):
    pass


class SubtitleFormatError(SubtitleError):
    pass


class SubtitleToolUnavailable(SubtitleError):
    """ffmpeg/ffprobe غير متوفر."""


# ---------------------------------------------------------------------------
# صيغ الترجمة
# ---------------------------------------------------------------------------

class SubtitleFormat(str, Enum):
    SRT = "srt"
    VTT = "vtt"
    ASS = "ass"
    SSA = "ssa"
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: Any) -> "SubtitleFormat":
        if isinstance(value, cls):
            return value
        t = str(value or "").strip().lower().lstrip(".")
        if t in ("srt", "subrip"):
            return cls.SRT
        if t in ("vtt", "webvtt"):
            return cls.VTT
        if t == "ass":
            return cls.ASS
        if t == "ssa":
            return cls.SSA
        return cls.UNKNOWN


class SubtitleSource(str, Enum):
    EMBEDDED = "embedded"
    EXTERNAL = "external"
    SUBDL = "subdl"
    UNKNOWN = "unknown"


_SUB_EXT = (".srt", ".vtt", ".ass", ".ssa")


def detect_format(text_or_filename: Optional[str]) -> SubtitleFormat:
    """اكتشاف الصيغة من اسم ملف أو من المحتوى."""
    if not text_or_filename:
        return SubtitleFormat.UNKNOWN
    s = text_or_filename.strip()
    low = s.lower()
    # اسم ملف؟
    if low.endswith(_SUB_EXT):
        return SubtitleFormat.from_value(os.path.splitext(low)[1].lstrip("."))
    if "\n" not in s and len(s) < 256 and not s.startswith(("[Script Info]", "WEBVTT", "[V4", "[Events]")):
        # قد يكون اسماً بلا امتداد معروف
        pass
    if s.startswith("WEBVTT"):
        return SubtitleFormat.VTT
    if "[Script Info]" in s or re.search(r"^\[V4\+?\s*Styles\]", s, re.IGNORECASE | re.MULTILINE):
        return SubtitleFormat.ASS if "[V4+" in s or "[V4+ Styles]" in s else SubtitleFormat.SSA
    if "[V4 Styles]" in s:
        return SubtitleFormat.SSA
    if "[Events]" in s and re.search(r"Dialogue\s*:", s, re.IGNORECASE):
        return SubtitleFormat.ASS
    if re.search(r"\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->", s):
        return SubtitleFormat.SRT
    return SubtitleFormat.UNKNOWN


# ---------------------------------------------------------------------------
# نموذج الترجمة
# ---------------------------------------------------------------------------

@dataclass
class EmbeddedSubtitle:
    """مسار ترجمة مدمج داخل الفيديو/البث."""
    stream_index: int
    codec: Optional[str] = None
    language: Optional[str] = None
    title: Optional[str] = None
    forced: bool = False
    default: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SubtitleTrack:
    """مسار ترجمة (مدمجة أو خارجية)."""
    id: Optional[str] = None
    language: Optional[str] = None
    name: Optional[str] = None
    format: SubtitleFormat = SubtitleFormat.UNKNOWN
    source: SubtitleSource = SubtitleSource.UNKNOWN
    path: Optional[str] = None                # ملف محلي
    url: Optional[str] = None                 # رابط خارجي/SubDL
    data: Optional[str] = None                # محتوى الترجمة إن وُجد
    embedded: Optional[EmbeddedSubtitle] = None
    forced: bool = False
    sdh: bool = False
    is_default: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.format = SubtitleFormat.from_value(self.format)
        if isinstance(self.source, str):
            self.source = SubtitleSource(self.source) if self.source in SubtitleSource._value2member_map_ else SubtitleSource.UNKNOWN

    @property
    def is_embedded(self) -> bool:
        return self.source is SubtitleSource.EMBEDDED or self.embedded is not None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["format"] = self.format.value
        d["source"] = self.source.value
        return d


@dataclass
class SubtitleFile:
    """ملف ترجمة على القرص."""
    path: str
    format: SubtitleFormat
    language: Optional[str] = None
    data: Optional[str] = None
    name: Optional[str] = None


# ---------------------------------------------------------------------------
# إعدادات الترجمة (الخصائص الاحترافية)
# ---------------------------------------------------------------------------

class SubtitleColor(str, Enum):
    WHITE = "white"
    YELLOW = "yellow"
    BLACK = "black"
    RED = "red"
    GREEN = "green"
    BLUE = "blue"
    CYAN = "cyan"
    MAGENTA = "magenta"
    CUSTOM = "custom"

    @classmethod
    def from_value(cls, v: Any) -> "SubtitleColor":
        if isinstance(v, cls):
            return v
        try:
            return cls(str(v).strip().lower())
        except ValueError:
            return cls.CUSTOM


class SubtitlePosition(str, Enum):
    TOP = "top"
    MIDDLE = "middle"
    BOTTOM = "bottom"


@dataclass
class SubtitleSettings:
    """خصائص الترجمة القابلة للتحكم."""
    enabled: bool = True
    language: str = "en"
    preferred_languages: List[str] = field(default_factory=lambda: ["en"])
    delay_ms: int = 0                        # إزاحة التوقيت (مللي ثانية)؛ موجب=أبطأ
    sync_offset_seconds: float = 0.0         # إزاحة بالثواني (تُضاف لـ delay_ms)
    font_size: int = 28                      # حجم الخط
    color: SubtitleColor = SubtitleColor.WHITE
    custom_color_hex: Optional[str] = None   # #RRGGBB عند CUSTOM
    position: SubtitlePosition = SubtitlePosition.BOTTOM
    prefer_embedded: bool = False            # تفضيل المدمجة أم الخارجية
    forced_only: bool = False
    subtitle_path: Optional[str] = None
    # إعدادات SubDL (خارجية/قابلة للتغيير؛ فارغ → env ثم ملف subdl_key.txt)
    subdl_api_key: Optional[str] = None
    subdl_base_url: str = "https://api.subdl.com/api/v1"
    subdl_language: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.color = SubtitleColor.from_value(self.color)
        if isinstance(self.position, str):
            try:
                self.position = SubtitlePosition(self.position.lower())
            except ValueError:
                self.position = SubtitlePosition.BOTTOM
        if isinstance(self.language, str):
            self.language = self.language.lower()
        self.preferred_languages = [str(x).lower() for x in (self.preferred_languages or [self.language])]

    @property
    def total_delay_ms(self) -> int:
        return int(self.delay_ms + round(self.sync_offset_seconds * 1000.0))

    @property
    def total_offset_seconds(self) -> float:
        return self.total_delay_ms / 1000.0

    def set_language(self, lang: str) -> None:
        self.language = (lang or "").lower()

    def set_delay_ms(self, ms: int) -> None:
        self.delay_ms = int(ms)

    def set_delay_seconds(self, seconds: float) -> None:
        self.sync_offset_seconds = float(seconds)

    def set_font_size(self, size: int) -> None:
        self.font_size = max(1, int(size))

    def set_color(self, color: Union[str, SubtitleColor], custom_hex: Optional[str] = None) -> None:
        self.color = SubtitleColor.from_value(color)
        if custom_hex is not None:
            self.custom_color_hex = custom_hex

    def set_position(self, position: Union[str, SubtitlePosition]) -> None:
        self.position = SubtitlePosition(str(position).lower()) if str(position).lower() in (
            "top", "middle", "bottom") else SubtitlePosition.BOTTOM

    def to_dict(self, include_secret: bool = False) -> Dict[str, Any]:
        """قاموس الإعدادات؛ مفتاح SubDL مقنّع افتراضياً ولا يظهر إلا بـ include_secret=True (للحفظ الداخلي)."""
        d = asdict(self)
        d["color"] = self.color.value
        d["position"] = self.position.value
        if not include_secret:
            if d.get("subdl_api_key"):
                d["subdl_api_key"] = mask_secret(d["subdl_api_key"])
            extra = d.get("extra")
            if isinstance(extra, dict):
                for k in list(extra.keys()):
                    lk = str(k).lower()
                    if any(s in lk for s in ("api_key", "apikey", "password", "token", "secret")) and extra[k]:
                        extra[k] = mask_secret(extra[k])
        return d

    def save(self, path: str) -> None:
        """حفظ JSON بصلاحيات 0600 (قد يحتوي مفتاح SubDL الحقيقي داخلياً)."""
        path = os.fspath(path)
        directory = os.path.dirname(path) or "."
        os.makedirs(directory, exist_ok=True)
        tmp = "%s.tmp.%d.%d" % (path, os.getpid(), threading.get_ident())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(include_secret=True), fh, ensure_ascii=False, indent=2)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    @classmethod
    def load(cls, path: str) -> "SubtitleSettings":
        raw = read_file_limited(os.fspath(path), 10 * 1024 * 1024)
        data = json.loads(raw.decode("utf-8-sig"))
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_player_args(self) -> Dict[str, Any]:
        """خيارات مرتجعة لتمريرها لمشغل Enigma2 (best-effort، آمنة)."""
        return {
            "subtitles_enabled": self.enabled,
            "subtitle_language": self.language,
            "subtitle_delay_ms": self.total_delay_ms,
            "subtitle_font_size": self.font_size,
            "subtitle_color": self.custom_color_hex if self.color is SubtitleColor.CUSTOM and self.custom_color_hex else self.color.value,
            "subtitle_position": self.position.value,
            "subtitle_path": self.subtitle_path,
            "prefer_embedded": self.prefer_embedded,
        }


# ---------------------------------------------------------------------------
# التوقيت + التحويل
# ---------------------------------------------------------------------------

_TS_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,\.](\d{1,3})")
_ASS_TS_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[\.](\d{1,3})")


def parse_timestamp(ts: str) -> int:
    """تحويل توقيت SRT/VTT/ASS إلى مللي ثانية. يقبل `HH:MM:SS,mmm`,`HH:MM:SS.mmm`,`H:MM:SS.cc`,`MM:SS.mmm`."""
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            h = int(parts[0]); m = int(parts[1])
            sec_parts = parts[2].split(".")
            sec = int(sec_parts[0])
            frac = sec_parts[1] if len(sec_parts) > 1 else "0"
        elif len(parts) == 2:
            h = 0; m = int(parts[0])
            sec_parts = parts[1].split(".")
            sec = int(sec_parts[0]); frac = sec_parts[1] if len(sec_parts) > 1 else "0"
        else:
            return 0
        frac = (frac + "000")[:3]
        ms = int(frac)
        return max(0, ((h * 3600 + m * 60 + sec) * 1000) + ms)
    except (ValueError, IndexError):
        return 0


def format_timestamp(ms: int, sep: str = ",") -> str:
    """مللي ثانية → `HH:MM:SS,mmm` (SRT) أو `.mmm` (VTT)."""
    ms = max(0, int(round(ms)))
    h = ms // 3600000
    rem = ms % 3600000
    m = rem // 60000
    rem %= 60000
    s = rem // 1000
    milli = rem % 1000
    return "%02d:%02d:%02d%s%03d" % (h, m, s, sep, milli)


def ms_to_srt(ms: int) -> str:
    return format_timestamp(ms, ",")


def clean_ass_text(text: str) -> str:
    r"""تنظيف نص ASS/SSA: أسطر + إزالة وسوم التنسيق `{\...}` + drawing."""
    t = text
    t = t.replace("\\N", "\n").replace("\\n", "\n").replace("\\N", "\n")
    t = t.replace("\\h", " ").replace("\\H", " ")
    t = re.sub(r"\{[^}]*\}", "", t)          # override tags + karaoke
    t = re.sub(r"\{\\p[01]\}.*?\{\\p0\}", "", t, flags=re.DOTALL)  # vector drawings
    t = t.replace("\\", "")
    # ضغط مسافات الأسطر
    lines = [ln.strip() for ln in t.replace("\r", "\n").split("\n")]
    lines = [ln for ln in lines if ln != ""]
    return "\n".join(lines).strip()


def ass_to_srt(text: str) -> str:
    """تحويل ترجمة ASS/SSA إلى SRT نظيف ومتوافق."""
    if not text:
        return ""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_events = False
    fmt: Optional[List[str]] = None
    default_fmt = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]
    events: List[Tuple[int, int, str]] = []

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if line.startswith("["):
            in_events = (low == "[events]")
            continue
        if not in_events:
            continue
        if low.startswith("format:"):
            fmt = [x.strip().lower() for x in line.split(":", 1)[1].split(",")]
            continue
        if low.startswith("dialogue:") or low.startswith("dialogue :"):
            payload = line.split(":", 1)[1].lstrip()
            columns = fmt or default_fmt
            n = len(columns) - 1  # كل ما بعده هو Text
            parts = payload.split(",", n)
            if len(parts) < len(columns):
                # أكمل ناقص
                parts += [""] * (len(columns) - len(parts))
            mapping = {columns[i]: parts[i] for i in range(min(len(columns), len(parts)))}
            start_s = mapping.get("start", "")
            end_s = mapping.get("end", "")
            content = mapping.get("text", "")
            start_ms = parse_timestamp(start_s)
            end_ms = parse_timestamp(end_s)
            content = clean_ass_text(content)
            if content:
                events.append((start_ms, end_ms, content))

    events.sort(key=lambda e: (e[0], e[1]))
    out: List[str] = []
    for i, (start_ms, end_ms, content) in enumerate(events, start=1):
        out.append(str(i))
        out.append("%s --> %s" % (ms_to_srt(start_ms), ms_to_srt(end_ms)))
        out.append(content)
        out.append("")
    return "\n".join(out).strip() + ("\n" if out else "")


def convert_to_srt(text: str, src_format: Union[str, SubtitleFormat, None] = None) -> str:
    """تحويل ترجمة (ASS/SSA أساساً) إلى SRT. SRT يُنظَّف ويُعاد، VTT يُحوَّل تقريبياً."""
    if not text:
        return ""
    fmt = SubtitleFormat.from_value(src_format) if src_format else detect_format(text)
    if fmt in (SubtitleFormat.ASS, SubtitleFormat.SSA) or (fmt is SubtitleFormat.UNKNOWN and "[Events]" in text):
        return ass_to_srt(text)
    if fmt is SubtitleFormat.VTT:
        return _vtt_to_srt(text)
    if fmt is SubtitleFormat.SRT:
        return _normalize_srt(text)
    # محاولة ASS ثم إعادة كما هو
    if re.search(r"Dialogue\s*:", text, re.IGNORECASE):
        return ass_to_srt(text)
    return _normalize_srt(text)


def _normalize_srt(text: str) -> str:
    # إعادة ترقيم + تنظيف
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", body.strip())
    out: List[str] = []
    idx = 0
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        # احذف رقم الترقيم إن وُجد
        if re.fullmatch(r"\d+", lines[0].strip()):
            lines = lines[1:]
        if not lines:
            continue
        time_line = lines[0].strip()
        if "-->" not in time_line:
            continue
        content_lines = lines[1:]
        idx += 1
        out.append(str(idx))
        out.append(time_line)
        out.extend(content_lines)
        out.append("")
    return "\n".join(out).strip() + ("\n" if out else "")


def _vtt_to_srt(text: str) -> str:
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    body = re.sub(r"^WEBVTT.*$", "", body, count=1, flags=re.MULTILINE).strip()
    blocks = re.split(r"\n\s*\n", body)
    out: List[str] = []
    idx = 0
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        time_idx = None
        for i, ln in enumerate(lines):
            if "-->" in ln:
                time_idx = i
                break
        if time_idx is None:
            continue
        ts = _convert_vtt_time_line(lines[time_idx].strip())
        content = lines[time_idx + 1:]
        idx += 1
        out.append(str(idx)); out.append(ts); out.extend(content); out.append("")
    return "\n".join(out).strip() + ("\n" if out else "")


def _convert_vtt_time_line(time_line: str) -> str:
    parts = time_line.split("-->")

    def conv(t: str) -> str:
        t = t.strip().split()[0] if t.strip().split() else "00:00:00.000"
        if t.count(":") == 1:
            t = "00:" + t
        return t.replace(".", ",")

    left = conv(parts[0])
    right = conv(parts[1]) if len(parts) > 1 else left
    return "%s --> %s" % (left, right)


def shift_srt(srt_text: str, offset_seconds: float) -> str:
    """إزاحة توقيت SRT بمقدار `offset_seconds` (موجب=تأخير). لا يهبط تحت 0."""
    offset_ms = int(round(offset_seconds * 1000.0))

    def _repl(match: re.Match) -> str:
        start_ms = parse_timestamp(match.group(1).replace(",", "."))
        end_ms = parse_timestamp(match.group(2).replace(",", "."))
        start_ms = max(0, start_ms + offset_ms)
        end_ms = max(0, end_ms + offset_ms)
        return "%s --> %s" % (ms_to_srt(start_ms), ms_to_srt(end_ms))

    pattern = re.compile(r"(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})")
    return pattern.sub(_repl, srt_text)


def apply_delay(srt_text: str, offset_seconds: float) -> str:
    """تطبيق إزاحة الترجمة."""
    return shift_srt(srt_text, offset_seconds)


def apply_settings_to_srt(srt_text: str, settings: SubtitleSettings) -> str:
    """تطبيق إزاحة التوقيت من الإعدادات على SRT."""
    return shift_srt(srt_text, settings.total_offset_seconds)


# ---------------------------------------------------------------------------
# ملفات الترجمة على القرص
# ---------------------------------------------------------------------------

def list_subtitle_files(directory: str, recursive: bool = False) -> List[SubtitleFile]:
    """سرد ملفات الترجمة في مجلد."""
    out: List[SubtitleFile] = []
    if not os.path.isdir(directory):
        return out

    def _iter(d: str):
        for entry in sorted(os.listdir(d)):
            full = os.path.join(d, entry)
            if os.path.isdir(full):
                if recursive:
                    yield from _iter(full)
            else:
                yield full

    for full in _iter(directory):
        low = full.lower()
        if low.endswith(_SUB_EXT):
            fmt = SubtitleFormat.from_value(os.path.splitext(low)[1].lstrip("."))
            out.append(SubtitleFile(path=full, format=fmt, name=os.path.basename(full)))
    return out


def find_embedded(tracks: Optional[List[EmbeddedSubtitle]]) -> List[EmbeddedSubtitle]:
    return list(tracks or [])


def collect_tracks(embedded: Optional[List[EmbeddedSubtitle]] = None,
                   external_files: Optional[List[Union[SubtitleFile, str]]] = None,
                   extra_tracks: Optional[List[SubtitleTrack]] = None) -> List[SubtitleTrack]:
    """دمج الترجمات المدمجة + الملفات الخارجية + مسارات إضافية في قائمة `SubtitleTrack`."""
    out: List[SubtitleTrack] = []
    for e in embedded or []:
        out.append(SubtitleTrack(
            id="embedded:%d" % e.stream_index, language=e.language, name=e.title or ("Embedded %d" % e.stream_index),
            format=SubtitleFormat.from_value(e.codec or ""), source=SubtitleSource.EMBEDDED,
            embedded=e, forced=e.forced, is_default=e.default,
        ))
    for f in external_files or []:
        if isinstance(f, str):
            fmt = SubtitleFormat.from_value(os.path.splitext(f)[1].lstrip("."))
            out.append(SubtitleTrack(id=f, name=os.path.basename(f), format=fmt,
                                     source=SubtitleSource.EXTERNAL, path=f))
        else:
            out.append(SubtitleTrack(id=f.path, name=f.name or os.path.basename(f.path), format=f.format,
                                     source=SubtitleSource.EXTERNAL, path=f.path, language=f.language, data=f.data))
    out.extend(extra_tracks or [])
    return out


# ---------------------------------------------------------------------------
# استخراج الترجمة المدمجة (ffmpeg/ffprobe اختياري)
# ---------------------------------------------------------------------------

def _run_tool(cmd: List[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout)  # nosec B603
    except FileNotFoundError as exc:
        raise SubtitleToolUnavailable("الأداة غير متوفرة: %s" % cmd[0]) from exc
    except subprocess.TimeoutExpired as exc:
        raise SubtitleError("انتهت مهلة الأداة: %s" % cmd[0]) from exc


def ffprobe_subtitle_streams(video_path: str, ffprobe: str = "ffprobe", timeout: float = 15.0) -> List[EmbeddedSubtitle]:
    """اكتشاف الترجمات المدمجة عبر ffprobe إن توفّر؛ وإلا `SubtitleToolUnavailable`."""
    cmd = [ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-select_streams", "s", video_path]
    res = _run_tool(cmd, timeout)
    try:
        data = json.loads(res.stdout.decode("utf-8", errors="replace") or "{}")
    except ValueError as exc:
        raise SubtitleError("ffprobe أعاد JSON غير صالح") from exc
    out: List[EmbeddedSubtitle] = []
    for st in data.get("streams", []):
        tags = st.get("tags") or {}
        out.append(EmbeddedSubtitle(
            stream_index=int(st.get("index", len(out))),
            codec=st.get("codec_name"),
            language=tags.get("language"),
            title=tags.get("title"),
            forced=bool(st.get("disposition", {}).get("forced")),
            default=bool(st.get("disposition", {}).get("default")),
            extra=st,
        ))
    return out


def extract_embedded_subtitle(video_path: str, stream_index: int, out_path: str,
                              ffmpeg: str = "ffmpeg", timeout: float = 60.0,
                              convert_to_srt_format: bool = True) -> SubtitleFile:
    """استخراج ترجمة مدمجة من فيديو عبر ffmpeg إن توفّر."""
    os.makedirs(os.path.dirname(os.fspath(out_path)) or ".", exist_ok=True)
    cmd = [ffmpeg, "-y", "-i", video_path, "-map", "0:%d" % stream_index, out_path]
    res = _run_tool(cmd, timeout)
    if res.returncode != 0 or not os.path.exists(out_path):
        raise SubtitleError("فشل استخراج الترجمة المدمجة: %s" % res.stderr.decode("utf-8", errors="replace")[:200])
    fmt = SubtitleFormat.from_value(os.path.splitext(out_path)[1].lstrip("."))
    data = None
    try:
        with open(out_path, "r", encoding="utf-8", errors="replace") as fh:
            data = fh.read()
    except OSError:
        data = None
    if convert_to_srt_format and fmt in (SubtitleFormat.ASS, SubtitleFormat.SSA, SubtitleFormat.VTT):
        converted = convert_to_srt(data or "", fmt)
        srt_path = os.path.splitext(out_path)[0] + ".srt"
        with open(srt_path, "w", encoding="utf-8") as fh:
            fh.write(converted)
        return SubtitleFile(path=srt_path, format=SubtitleFormat.SRT, data=converted, name=os.path.basename(srt_path))
    return SubtitleFile(path=out_path, format=fmt, data=data, name=os.path.basename(out_path))


# ---------------------------------------------------------------------------
# SubDL
# ---------------------------------------------------------------------------

@dataclass
class SubDLResult:
    """نتيجة بحث SubDL."""
    name: Optional[str] = None
    release_name: Optional[str] = None
    language: Optional[str] = None
    format: SubtitleFormat = SubtitleFormat.UNKNOWN
    download_url: Optional[str] = None
    url: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    featured: bool = False
    hi: bool = False                # hearing impaired
    raw: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.format = SubtitleFormat.from_value(self.format)


@dataclass
class DownloadedSubtitle:
    """ترجمة محمّلة."""
    path: str
    format: SubtitleFormat
    data: Optional[str] = None
    language: Optional[str] = None
    srt_path: Optional[str] = None
    raw_files: List[str] = field(default_factory=list)


class SubDLClient:
    """عميل SubDL API."""

    def __init__(self, api_key: Optional[str] = None, *, base_url: str = "https://api.subdl.com/api/v1",
                 download_base_url: str = "https://dl.subdl.com", timeout: float = 20.0, retries: int = 2,
                 user_agent: Optional[str] = None, language: str = "en", verify_tls: bool = True,
                 search_path: str = "/subtitles", session: Any = None,
                 api_key_file: Optional[Union[str, os.PathLike]] = None) -> None:
        # الأولوية: وسيط صريح > env SUBDL_API_KEY > ملف TXT (الإعدادات عبر from_settings قبل الملف)
        self.api_key = (
            _clean_api_key(api_key)
            or _clean_api_key(os.environ.get("SUBDL_API_KEY"))
            or load_subdl_api_key(api_key_file)
        )
        self.base_url = base_url.rstrip("/")
        self.download_base_url = download_base_url.rstrip("/")
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.user_agent = user_agent or "MultiPortalPlayer/1.0"
        self.language = (language or "en").lower()
        self.verify_tls = verify_tls
        self.search_path = search_path if search_path.startswith("/") else "/" + search_path

    # ------------------------------------------------------------------
    @classmethod
    def from_settings(cls, settings: "SubtitleSettings", **overrides: Any) -> "SubDLClient":
        """إنشاء عميل من الإعدادات. أولوية المفتاح: override صريح > env > إعدادات > ملف TXT."""
        explicit = overrides.pop("api_key", None)
        api_key_file = overrides.pop("api_key_file", None)
        resolved = (
            _clean_api_key(explicit)
            or _clean_api_key(os.environ.get("SUBDL_API_KEY"))
            or _clean_api_key(getattr(settings, "subdl_api_key", None))
            or load_subdl_api_key(api_key_file)
        )
        kwargs = dict(
            api_key=resolved,
            base_url=settings.subdl_base_url or "https://api.subdl.com/api/v1",
            language=settings.subdl_language or settings.language or "en",
        )
        kwargs.update(overrides)
        return cls(**kwargs)

    # ------------------------------------------------------------------
    def _http_kwargs(self, max_bytes: Optional[int] = None) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {"timeout": self.timeout, "retries": self.retries,
                                  "user_agent": self.user_agent,
                                  "verify_tls": self.verify_tls, "provider": "subdl"}
        if max_bytes is not None:
            kwargs["max_bytes"] = int(max_bytes)
        return kwargs

    def _api(self, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.api_key:
            raise SubDLError(_MISSING_KEY_MESSAGE)
        query = {k: v for k, v in params.items() if v is not None and v != ""}
        query.setdefault("api_key", self.api_key)
        from urllib.parse import urlencode
        url = self.base_url + self.search_path + "?" + urlencode(query)
        try:
            url = validate_http_url(url)
        except ValueError as exc:
            raise SubDLError("SubDL: %s" % redact_text(exc)) from exc
        try:
            resp = http_request(url, **self._http_kwargs(max_bytes=MAX_SUBTITLE_DOWNLOAD_BYTES))
        except (ProviderError, NetworkError, ProviderTimeoutError) as exc:
            raise SubDLError("SubDL request failed: %s" % redact_text(exc)) from exc
        if len(getattr(resp, "body", b"") or b"") > MAX_SUBTITLE_DOWNLOAD_BYTES:
            raise SubDLError("SubDL: الاستجابة أكبر من الحد المسموح (%d بايت)" % MAX_SUBTITLE_DOWNLOAD_BYTES)
        try:
            data = resp.json()
        except ProviderError as exc:
            raise SubDLError("SubDL: استجابة غير صالحة") from exc
        if isinstance(data, dict) and data.get("status") is False:
            raise SubDLError("SubDL: %s" % redact_text(data.get("error") or data.get("message") or "error"))
        return data if isinstance(data, dict) else {"subtitles": data}

    # ------------------------------------------------------------------
    def search_subtitles(self, *, title: Optional[str] = None, film_name: Optional[str] = None,
                         language: Optional[str] = None, languages: Optional[Union[str, List[str]]] = None,
                         year: Optional[Union[int, str]] = None, season_number: Optional[int] = None,
                         episode_number: Optional[int] = None, type: Optional[str] = None,  # noqa: A002
                         imdb_id: Optional[str] = None, tmdb_id: Optional[str] = None,
                         subs_per_page: Optional[int] = None, **extra: Any) -> List[SubDLResult]:
        """البحث عن ترجمات SubDL. `type`: `movie` أو `tv`."""
        langs = languages if languages is not None else (language or self.language)
        if isinstance(langs, list):
            langs = ",".join(str(x).lower() for x in langs)
        params: Dict[str, Any] = {
            "film_name": title or film_name,
            "languages": (str(langs).lower() if langs else None),
            "year": year,
            "season_number": season_number,
            "episode_number": episode_number,
            "type": type,
            "imdb_id": imdb_id,
            "tmdb_id": tmdb_id,
            "subs_per_page": subs_per_page,
        }
        params.update(extra)
        data = self._api(params)
        subs = data.get("subtitles") or data.get("data") or data.get("results") or []
        if isinstance(subs, dict):
            subs = [subs]
        return [_subdl_result_from_raw(s) for s in subs if isinstance(s, dict)]

    # alias
    def search(self, *args: Any, **kwargs: Any) -> List[SubDLResult]:
        return self.search_subtitles(*args, **kwargs)

    # ------------------------------------------------------------------
    def download_subtitle(self, result_or_url: Union[SubDLResult, str], *, output_dir: Optional[str] = None,
                          language: Optional[str] = None, convert_to_srt_format: bool = False,
                          **_: Any) -> List[DownloadedSubtitle]:
        """تحميل ترجمة (مع فك ضغط `.zip`) إلى مجلد، بحدود حجم/أعضاء صارمة.

        http/https فقط؛ إجمالي التحميل <= 32MB؛ ZIP <= 100 عضو،
        <= 10MB لكل ملف، <= 32MB مفكوكاً إجمالاً. الأسماء المكررة
        تُعاد تسميتها (name_1.ext) ولا تُكتب فوق ملف موجود بصمت.
        """
        url = self._download_url(result_or_url)
        if not url:
            raise SubDLError("SubDL: لا يوجد رابط تحميل")
        url = str(url).strip()
        if url.startswith("//"):
            url = "https:" + url
        elif not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", url):
            url = self.download_base_url + ("" if url.startswith("/") else "/") + url
        try:
            url = validate_http_url(url)
        except ValueError as exc:
            raise SubDLError("SubDL: %s" % redact_text(exc)) from exc
        try:
            resp = http_request(url, **self._http_kwargs(max_bytes=MAX_SUBTITLE_DOWNLOAD_BYTES))
        except (ProviderError, NetworkError, ProviderTimeoutError) as exc:
            raise SubDLError("SubDL download failed: %s" % redact_text(exc)) from exc

        payload = getattr(resp, "body", b"") or b""
        if len(payload) > MAX_SUBTITLE_DOWNLOAD_BYTES:
            raise SubDLError(
                "SubDL: التحميل أكبر من الحد المسموح (%d بايت)" % MAX_SUBTITLE_DOWNLOAD_BYTES)
        out_dir = output_dir or tempfile.mkdtemp(prefix="subdl_")
        os.makedirs(out_dir, exist_ok=True)
        lang = language or (result_or_url.language if isinstance(result_or_url, SubDLResult) else None) or self.language
        headers = getattr(resp, "headers", {}) or {}
        ctype = (headers.get("Content-Type") or headers.get("content-type") or "").lower()
        is_zip = url.lower().split("?", 1)[0].endswith(".zip") or payload[:2] == b"PK" or "zip" in ctype

        raw_files: List[str] = []
        # (safe_name, data) — تُجمع وتُفحص كاملة قبل كتابة أي ملف
        pending: List[Tuple[str, bytes]] = []
        if is_zip:
            try:
                zf = zipfile.ZipFile(io.BytesIO(payload))
            except zipfile.BadZipFile as exc:
                raise SubDLError("SubDL: ZIP غير صالح") from exc
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_SUBTITLE_ZIP_MEMBERS:
                raise SubDLError(
                    "SubDL: عدد ملفات ZIP (%d) يتجاوز الحد المسموح (%d)"
                    % (len(infos), MAX_SUBTITLE_ZIP_MEMBERS))
            total_unpacked = 0
            for info in infos:
                raw_files.append(info.filename)
                if info.file_size > MAX_SUBTITLE_FILE_BYTES:
                    raise SubDLError(
                        "SubDL: ملف داخل ZIP أكبر من الحد المسموح (%d بايت)" % MAX_SUBTITLE_FILE_BYTES)
                total_unpacked += max(0, info.file_size)
                if total_unpacked > MAX_SUBTITLE_UNPACKED_BYTES:
                    raise SubDLError(
                        "SubDL: الحجم المفكوك الإجمالي يتجاوز الحد المسموح (%d بايت)"
                        % MAX_SUBTITLE_UNPACKED_BYTES)
            total_read = 0
            for info in infos:
                base = os.path.basename(info.filename)
                if not base.lower().endswith(_SUB_EXT):
                    continue
                chunks: List[bytes] = []
                size = 0
                try:
                    with zf.open(info) as fh:
                        while True:
                            chunk = fh.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            total_read += len(chunk)
                            if size > MAX_SUBTITLE_FILE_BYTES:
                                raise SubDLError(
                                    "SubDL: ملف داخل ZIP أكبر من الحد المسموح (%d بايت)"
                                    % MAX_SUBTITLE_FILE_BYTES)
                            if total_read > MAX_SUBTITLE_UNPACKED_BYTES:
                                raise SubDLError(
                                    "SubDL: الحجم المفكوك الإجمالي يتجاوز الحد المسموح (%d بايت)"
                                    % MAX_SUBTITLE_UNPACKED_BYTES)
                            chunks.append(chunk)
                except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                    raise SubDLError("SubDL: ZIP غير صالح") from exc
                pending.append((_safe_filename(base), b"".join(chunks)))
        else:
            name = _safe_filename(os.path.basename(url.split("?", 1)[0]) or ("subtitle" + _guess_ext(ctype)))
            if not name.lower().endswith(_SUB_EXT):
                name += _guess_ext(ctype) if "." not in name else ".srt"
            pending.append((name, payload))

        written: List[str] = []
        used = set()
        for safe, data in pending:
            dest = _unique_dest(out_dir, safe, used)
            with open(dest, "wb") as fh:
                fh.write(data)
            written.append(dest)

        results: List[DownloadedSubtitle] = []
        for path in written:
            fmt = SubtitleFormat.from_value(os.path.splitext(path)[1].lstrip("."))
            try:
                with open(path, "rb") as fh:
                    data = decode_subtitle_bytes(fh.read())
            except OSError:
                data = None
            srt_path = None
            if convert_to_srt_format and fmt in (SubtitleFormat.ASS, SubtitleFormat.SSA, SubtitleFormat.VTT):
                wanted = os.path.splitext(os.path.basename(path))[0] + ".srt"
                srt_path = _unique_dest(out_dir, wanted, used)
                with open(srt_path, "w", encoding="utf-8") as fh:
                    fh.write(convert_to_srt(data or "", fmt))
            results.append(DownloadedSubtitle(path=path, format=fmt, data=data, language=lang,
                                              srt_path=srt_path, raw_files=raw_files))
        return results

    def _download_url(self, result_or_url: Union[SubDLResult, str]) -> Optional[str]:
        if isinstance(result_or_url, str):
            return result_or_url
        raw = result_or_url.raw or {}
        return (result_or_url.download_url or result_or_url.url
                or raw.get("download_url") or raw.get("url") or raw.get("zip_url") or raw.get("file")
                or raw.get("download_link"))

    # ------------------------------------------------------------------
    # خيوط
    # ------------------------------------------------------------------
    def search_async(self, callback: Optional[Callable[[List[SubDLResult]], None]] = None,
                     errback: Optional[Callable[[BaseException], None]] = None, **kwargs: Any):
        return run_async(self.search_subtitles, callback=callback, errback=errback, **kwargs)

    def download_async(self, result_or_url: Union[SubDLResult, str],
                       callback: Optional[Callable[[List[DownloadedSubtitle]], None]] = None,
                       errback: Optional[Callable[[BaseException], None]] = None, **kwargs: Any):
        return run_async(self.download_subtitle, result_or_url, callback=callback, errback=errback, **kwargs)


def _subdl_result_from_raw(s: Dict[str, Any]) -> SubDLResult:
    def _to_int(v):
        try:
            return int(float(v)) if v not in (None, "") else None
        except (TypeError, ValueError):
            return None
    fmt = s.get("format") or s.get("extension") or s.get("sub_format") or _ext_from_url(s.get("download_url") or s.get("url") or "")
    return SubDLResult(
        name=s.get("name") or s.get("release_name") or s.get("title"),
        release_name=s.get("release_name") or s.get("name"),
        language=(s.get("language") or s.get("lang") or s.get("language_code") or "").lower() or None,
        format=SubtitleFormat.from_value(fmt or ""),
        download_url=s.get("download_url") or s.get("url") or s.get("zip_url") or s.get("file") or s.get("download_link"),
        url=s.get("url"),
        season=_to_int(s.get("season") or s.get("season_number")),
        episode=_to_int(s.get("episode") or s.get("episode_number")),
        featured=bool(s.get("featured")),
        hi=bool(s.get("hi") or s.get("hearing_impaired") or s.get("sdh")),
        raw=s,
    )


def _ext_from_url(url: str) -> Optional[str]:
    low = url.lower().split("?", 1)[0]
    for ext in _SUB_EXT + (".zip",):
        if low.endswith(ext):
            return ext.lstrip(".")
    return None


def _guess_ext(ctype: str) -> str:
    if "vtt" in ctype:
        return ".vtt"
    return ".srt"


def _unique_dest(out_dir: str, safe_name: str, used: set) -> str:
    """مسار غير مستخدم داخل out_dir: يعيد التسمية name_1.ext بدل الكتابة فوق موجود."""
    stem, ext = os.path.splitext(safe_name)
    candidate = safe_name
    counter = 1
    while candidate.lower() in used or os.path.exists(os.path.join(out_dir, candidate)):
        candidate = "%s_%d%s" % (stem, counter, ext)
        counter += 1
    used.add(candidate.lower())
    return os.path.join(out_dir, candidate)


def _safe_filename(name: str) -> str:
    name = os.path.basename(name)
    name = re.sub(r"[^\w\.\-]+", "_", name, flags=re.UNICODE)
    return name or "subtitle"


# ---------------------------------------------------------------------------
# إعدادات ترجمة خارجية (SubtitleSettingsStore)
# ---------------------------------------------------------------------------

class SubtitleSettingsStore:
    """حفظ/تحميل `SubtitleSettings` (+ subdl_api_key...) من ملف JSON خارجي."""

    def __init__(self, path: str, settings: Optional[SubtitleSettings] = None) -> None:
        self.path = os.fspath(path)
        self.settings = settings or SubtitleSettings()

    def load(self) -> SubtitleSettings:
        if os.path.exists(self.path):
            try:
                self.settings = SubtitleSettings.load(self.path)
            except (ValueError, OSError, TypeError):
                pass
        # لا نكتب مفتاح env داخل الإعدادات المحفوظة؛ الأولوية تُحسم عند الاستعمال
        return self.settings

    def save(self) -> None:
        self.settings.save(self.path)

    def update(self, **changes: Any) -> SubtitleSettings:
        for k, v in changes.items():
            if hasattr(self.settings, k):
                setattr(self.settings, k, v)
        self.save()
        return self.settings

    # SubDL key
    def set_subdl_api_key(self, api_key: Optional[str]) -> None:
        self.settings.subdl_api_key = api_key or None
        self.save()

    def effective_subdl_api_key(self) -> str:
        """env > إعدادات محفوظة > ملف TXT في مجلد بيانات الإضافة."""
        return (
            _clean_api_key(os.environ.get("SUBDL_API_KEY"))
            or _clean_api_key(self.settings.subdl_api_key)
            or load_subdl_api_key()
        )

    def make_subdl(self, **kwargs: Any) -> SubDLClient:
        return SubDLClient.from_settings(self.settings, **kwargs)


_NOISE_WORDS = {
    "hd","fhd","uhd","4k","8k","sd","720p","1080p","2160p","480p","360p",
    "bluray","blu-ray","web-dl","webdl","webrip","hdrip","dvdrip","brrip",
    "hdtv","x264","x265","h264","h265","hevc","aac","ac3","dts","hdr",
    "ar","en","fr","es","tr","de","it","arabic","english","french","multi","subbed","dubbed","subtitle",
    "subtitles","vosfr","vostfr","truefrench","cam","ts","telesync",
    "مترجم","مدبلج","فيلم","مسلسل","عربي","انجليزي","إنجليزي","فرنسي","جودة","عالية",
}
_COUNTRY_WORDS = {"egypt","egyptian","مصر","مصري","arab","saudi","morocco",
                  "algeria","tunisia","lebanon","syria","jordan","iraq",
                  "kuwait","qatar","uae","turkish","turkey","india","indian"}

def clean_film_title(raw):
    """تنظيف اسم فيلم للبحث: (اسم نظيف, سنة أو None)."""
    text = str(raw or "")
    year = None
    m = re.search(r"\b(19\d{2}|20\d{2})\b", text)
    if m:
        year = int(m.group(1))
    # إزالة مقاطع بين أقواس/معقوفات
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", text)
    # فصل بفواصل شائعة وأخذ أطول مقطع ذي معنى
    text = re.sub(r"[┃│▎▏|]", "|", text.replace("_", " ").replace(".", " "))
    parts = re.split(r"\s*[|/\\:;،,]\s*|\s+-\s+", text)
    cleaned_parts = []
    for part in parts:
        words = []
        for w in part.split():
            lw = w.strip("-–—*★☆•·").lower()
            if not lw or lw in _NOISE_WORDS or lw in _COUNTRY_WORDS:
                continue
            if re.fullmatch(r"(19|20)\d{2}", lw):
                continue
            if re.fullmatch(r"s\d{1,2}e\d{1,2}", lw):
                continue
            words.append(w.strip("-–—*★☆•·"))
        if words:
            cleaned_parts.append(" ".join(words))
    if not cleaned_parts:
        return ("", year)
    # تفضيل مقطع لاتيني (إنجليزي) إن وجد، وإلا الأطول
    latin = [c for c in cleaned_parts if re.search(r"[A-Za-z]{2,}", c)]
    title = max(latin or cleaned_parts, key=len)
    title = re.sub(r"\s+", " ", title).strip(" -–—")
    title = re.sub(r"^(EN|FR|AR|ES|TR|DE|IT|MULTI|VOSTFR|VF|VO)\b\s*", "", title, flags=re.I)
    if not title and cleaned_parts:
        title = max(cleaned_parts, key=len)
    return (title, year)


def decode_subtitle_bytes(data):
    """فك ترميز ملف ترجمة: UTF-8 أولاً ثم Windows-1256 (عربي شائع)."""
    if isinstance(data, str):
        return data
    raw = bytes(data or b"")
    for enc in ("utf-8-sig", "cp1256"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def parse_srt_cues(text):
    """تحليل SRT إلى [(start_ms, end_ms, text)] مرتبة."""
    cues = []
    blocks = re.split(r"\n\s*\n", str(text or "").replace("\r\n", "\n"))
    for block in blocks:
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        timing = None
        body = []
        for ln in lines:
            m = re.match(r"(\d+:\d+:\d+[,\.]\d+)\s*-->\s*(\d+:\d+:\d+[,\.]\d+)", ln)
            if m:
                timing = (parse_timestamp(m.group(1)), parse_timestamp(m.group(2)))
            elif timing is not None:
                body.append(re.sub(r"<[^>]+>", "", ln))
        if timing and body:
            cues.append((timing[0], timing[1], "\n".join(body)))
    return sorted(cues)

def cue_at(cues, position_ms, delay_ms=0):
    """نص الترجمة عند موضع التشغيل مع التأخير."""
    t = int(position_ms) - int(delay_ms or 0)
    for start, end, text in cues or []:
        if start <= t <= end:
            return text
        if start > t:
            break
    return ""


# ---- تذكّر ملف الترجمة المختار لكل فيلم ----
def subtitle_choice_key(clean_title, year=None):
    """مفتاح ثابت للفيلم: الاسم النظيف + السنة (بلا روابط/أسرار)."""
    title = re.sub(r"\s+", " ", str(clean_title or "").strip().lower())
    return "%s|%s" % (title, int(year) if year else "")


def _choices_path(data_dir):
    return os.path.join(data_dir, "subtitles", "choices.json")


def save_subtitle_choice(data_dir, clean_title, year, language, srt_path):
    """حفظ اختيار الترجمة للفيلم؛ يُحفظ اسم الملف فقط داخل مجلد subtitles."""
    import json as _json
    base = os.path.basename(str(srt_path or ""))
    if not data_dir or not clean_title or not base:
        return False
    path = _choices_path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {}
    try:
        with open(path, encoding="utf-8") as fh:
            loaded = _json.load(fh)
        if isinstance(loaded, dict):
            data = loaded
    except Exception:
        pass
    data[subtitle_choice_key(clean_title, year)] = {
        "file": base, "lang": str(language or "ar"),
        "title": str(clean_title), "year": int(year) if year else None}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        _json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)
    return True


def load_subtitle_choice(data_dir, clean_title, year=None):
    """إرجاع مسار ملف الترجمة المحفوظ للفيلم إن وُجد على القرص، وإلا None."""
    import json as _json
    if not data_dir or not clean_title:
        return None
    try:
        with open(_choices_path(data_dir), encoding="utf-8") as fh:
            data = _json.load(fh)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    entry = data.get(subtitle_choice_key(clean_title, year))
    if entry is None:
        # سنة مختلفة/مفقودة بين مرتين: طابق الاسم النظيف وحده
        prefix = subtitle_choice_key(clean_title, None).rsplit("|", 1)[0] + "|"
        for key, value in data.items():
            if str(key).startswith(prefix):
                entry = value
                break
    if not isinstance(entry, dict):
        return None
    base = os.path.basename(str(entry.get("file") or ""))
    if not base:
        return None
    full = os.path.join(data_dir, "subtitles", base)
    return full if os.path.isfile(full) and os.path.getsize(full) > 0 else None



def clear_subtitle_choice(data_dir, clean_title, year=None):
    """فك ارتباط الترجمة المحفوظة بالفيلم؛ يعيد True إن حُذف اختيار."""
    import json as _json
    if not data_dir or not clean_title:
        return False
    path = _choices_path(data_dir)
    try:
        with open(path, encoding="utf-8") as fh:
            data = _json.load(fh)
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    prefix = subtitle_choice_key(clean_title, None).rsplit("|", 1)[0] + "|"
    keys = [k for k in data if str(k).startswith(prefix)]
    if not keys:
        return False
    for k in keys:
        del data[k]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        _json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)
    return True
