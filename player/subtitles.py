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
import os
import re
import subprocess
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

try:
    from ..providers.errors import NetworkError, ProviderError, ProviderTimeoutError
    from ..providers.http_client import request as http_request, run_async
except ImportError:  # pragma: no cover
    from providers.errors import NetworkError, ProviderError, ProviderTimeoutError  # type: ignore
    from providers.http_client import request as http_request, run_async  # type: ignore

__all__ = [
    "SubtitleFormat", "SubtitleSource", "SubtitleTrack", "EmbeddedSubtitle", "SubtitleFile",
    "SubtitleSettings", "SubtitleColor", "SubtitlePosition",
    "SubtitleError", "SubDLError", "SubtitleFormatError", "SubtitleToolUnavailable",
    "SubDLClient", "SubDLResult", "DownloadedSubtitle",
    "detect_format", "parse_timestamp", "format_timestamp", "ms_to_srt",
    "ass_to_srt", "convert_to_srt", "clean_ass_text", "shift_srt", "apply_delay",
    "list_subtitle_files", "find_embedded", "collect_tracks",
    "ffprobe_subtitle_streams", "extract_embedded_subtitle",
]

# ---------------------------------------------------------------------------
# SubDL
# ---------------------------------------------------------------------------
# مفتاح SubDL الافتراضي (يُغيّر/يُتجاوز عبر الإعدادات أو `SUBDL_API_KEY` أو `api_key=`)
SUBDL_DEFAULT_API_KEY = "TnGKoIbM2DAwrw9IrYF3OYyMBRqBWr1y"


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
    # إعدادات SubDL (خارجية/قابلة للتغيير؛ api_key فارغ → الافتراضي)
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

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["color"] = self.color.value
        d["position"] = self.position.value
        return d

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.fspath(path)) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "SubtitleSettings":
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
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
                 search_path: str = "/subtitles", session: Any = None) -> None:
        # api_key فارغ → SUBDL_DEFAULT_API_KEY؛ يمكن التجاوز؛ env `SUBDL_API_KEY`
        self.api_key = api_key or os.environ.get("SUBDL_API_KEY") or SUBDL_DEFAULT_API_KEY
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
        """إنشاء عميل SubDL من `SubtitleSettings` (+ overrides)."""
        kwargs = dict(
            api_key=settings.subdl_api_key or os.environ.get("SUBDL_API_KEY") or SUBDL_DEFAULT_API_KEY,
            base_url=settings.subdl_base_url or "https://api.subdl.com/api/v1",
            language=settings.subdl_language or settings.language or "en",
        )
        kwargs.update(overrides)
        return cls(**kwargs)

    # ------------------------------------------------------------------
    def _http_kwargs(self) -> Dict[str, Any]:
        return {"timeout": self.timeout, "retries": self.retries, "user_agent": self.user_agent,
                "verify_tls": self.verify_tls, "provider": "subdl"}

    def _api(self, params: Dict[str, Any]) -> Dict[str, Any]:
        query = {k: v for k, v in params.items() if v is not None and v != ""}
        if self.api_key:
            query.setdefault("api_key", self.api_key)
        from urllib.parse import urlencode
        url = self.base_url + self.search_path + "?" + urlencode(query)
        try:
            resp = http_request(url, **self._http_kwargs())
        except (ProviderError, NetworkError, ProviderTimeoutError) as exc:
            raise SubDLError("SubDL request failed: %s" % exc) from exc
        try:
            data = resp.json()
        except ProviderError as exc:
            raise SubDLError("SubDL: استجابة غير صالحة") from exc
        if isinstance(data, dict) and data.get("status") is False:
            raise SubDLError("SubDL: %s" % (data.get("error") or data.get("message") or "error"))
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
        """تحميل ترجمة (مع فك ضغط `.zip`) إلى مجلد. يُعاد قائمة ملفات."""
        url = self._download_url(result_or_url)
        if not url:
            raise SubDLError("SubDL: لا يوجد رابط تحميل")
        if not (url.lower().startswith("http://") or url.lower().startswith("https://")):
            url = self.download_base_url + ("" if url.startswith("/") else "/") + url
        try:
            resp = http_request(url, **self._http_kwargs())
        except (ProviderError, NetworkError, ProviderTimeoutError) as exc:
            raise SubDLError("SubDL download failed: %s" % exc) from exc

        out_dir = output_dir or tempfile.mkdtemp(prefix="subdl_")
        os.makedirs(out_dir, exist_ok=True)
        lang = language or (result_or_url.language if isinstance(result_or_url, SubDLResult) else None) or self.language

        raw_files: List[str] = []
        written: List[str] = []
        payload = resp.body
        ctype = (resp.headers.get("Content-Type") or resp.headers.get("content-type") or "").lower()
        is_zip = url.lower().endswith(".zip") or payload[:2] == b"PK" or "zip" in ctype

        if is_zip:
            try:
                zf = zipfile.ZipFile(io.BytesIO(payload))
            except zipfile.BadZipFile as exc:
                raise SubDLError("SubDL: ZIP غير صالح") from exc
            for member in zf.namelist():
                if member.endswith("/"):
                    continue
                raw_files.append(member)
                base = os.path.basename(member)
                if base.lower().endswith(_SUB_EXT):
                    data = zf.read(member)
                    safe = _safe_filename(base)
                    dest = os.path.join(out_dir, safe)
                    with open(dest, "wb") as fh:
                        fh.write(data)
                    written.append(dest)
        else:
            # ملف ترجمة مباشر
            name = _safe_filename(os.path.basename(url.split("?", 1)[0]) or ("subtitle" + _guess_ext(ctype)))
            if not name.lower().endswith(_SUB_EXT):
                name += ".srt"
            dest = os.path.join(out_dir, name)
            with open(dest, "wb") as fh:
                fh.write(payload)
            written.append(dest)

        results: List[DownloadedSubtitle] = []
        for path in written:
            fmt = SubtitleFormat.from_value(os.path.splitext(path)[1].lstrip("."))
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    data = fh.read()
            except OSError:
                data = None
            srt_path = None
            if convert_to_srt_format and fmt in (SubtitleFormat.ASS, SubtitleFormat.SSA, SubtitleFormat.VTT):
                srt_path = os.path.splitext(path)[0] + ".srt"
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
        # env override لمفتاح SubDL
        env_key = os.environ.get("SUBDL_API_KEY")
        if env_key:
            self.settings.subdl_api_key = env_key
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
        return self.settings.subdl_api_key or os.environ.get("SUBDL_API_KEY") or SUBDL_DEFAULT_API_KEY

    def make_subdl(self, **kwargs: Any) -> SubDLClient:
        return SubDLClient.from_settings(self.settings, **kwargs)
