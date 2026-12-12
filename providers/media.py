# -*- coding: utf-8 -*-
"""
نموذج محتوى موحّد لمزوّدات البث (providers.media).

يوحّد ما يعيده Stalker/Xtream/M3U إلى `MediaItem`/`Category`/`Series`.
يبقى `Source` (المرحلة 1) للمصادر؛ هذا للمحتوى داخل المصدر.
متوافق Python 3.8+.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

__all__ = ["MediaKind", "Category", "MediaItem", "Season", "Episode", "Series"]


class MediaKind(str, Enum):
    LIVE = "live"          # قناة مباشرة
    MOVIE = "movie"        # VOD فيلم
    SERIES = "series"      # مسلسل
    EPISODE = "episode"    # حلقة
    RADIO = "radio"        # راديو
    UNKNOWN = "unknown"

    @classmethod
    def from_value(cls, value: Any) -> "MediaKind":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.UNKNOWN
        t = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "live": cls.LIVE, "tv": cls.LIVE, "channel": cls.LIVE, "itv": cls.LIVE, "livetv": cls.LIVE,
            "movie": cls.MOVIE, "vod": cls.MOVIE, "film": cls.MOVIE, "video": cls.MOVIE,
            "series": cls.SERIES, "tv_series": cls.SERIES, "show": cls.SERIES,
            "episode": cls.EPISODE, "ep": cls.EPISODE,
            "radio": cls.RADIO, "audio": cls.RADIO,
        }
        return aliases.get(t, cls.UNKNOWN)

    def __str__(self) -> str:  # pragma: no cover
        return self.value


def _s(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return str(value).strip() or None


def _f(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Category:
    """تصنيف (مجموعة) داخل مصدر."""
    id: str
    name: str
    kind: MediaKind = MediaKind.UNKNOWN
    count: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = MediaKind.from_value(self.kind)
        self.id = _s(self.id) or ""
        self.name = _s(self.name) or ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        return d


@dataclass
class MediaItem:
    """عنصر محتوى موحّد (قناة مباشرة / فيلم / مسلسل / حلقة)."""
    id: str
    name: str
    kind: MediaKind = MediaKind.UNKNOWN
    provider: Optional[str] = None             # stalker | xtream | m3u
    source_id: Optional[str] = None
    source_name: Optional[str] = None
    stream_url: Optional[str] = None           # رابط نهائي إن عُرف
    stream_id: Optional[str] = None            # معرّف البث لدى المزوّد
    cmd: Optional[str] = None                  # أمر Stalker الخام (لـ create_link)
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    group: Optional[str] = None                # المجموعة (M3U group-title)
    logo: Optional[str] = None                 # شعار/غلاف
    tvg_id: Optional[str] = None               # معرّف EPG
    number: Optional[int] = None               # رقم القناة/الحلقة
    container_extension: Optional[str] = None  # mp4/mkv/ts...
    description: Optional[str] = None
    genre: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    duration: Optional[float] = None           # ثوانٍ إن عُرفت
    added: Optional[str] = None
    series_id: Optional[str] = None            # للحلقات
    season: Optional[int] = None
    episode: Optional[int] = None
    headers: Dict[str, str] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.kind = MediaKind.from_value(self.kind)
        self.id = _s(self.id) or ""
        self.name = _s(self.name) or ""
        self.rating = _f(self.rating)
        self.duration = _f(self.duration)
        if self.number is not None:
            try:
                self.number = int(self.number)
            except (TypeError, ValueError):
                self.number = None

    @property
    def title(self) -> str:
        return self.name

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MediaItem":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Episode:
    """حلقة مسلسل."""
    id: str
    title: str
    season: Optional[int] = None
    episode: Optional[int] = None
    stream_id: Optional[str] = None
    container_extension: Optional[str] = None
    stream_url: Optional[str] = None
    cmd: Optional[str] = None                  # أمر Stalker الخام (لـ create_link عند التشغيل)
    duration: Optional[float] = None
    description: Optional[str] = None
    logo: Optional[str] = None
    air_date: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.id = _s(self.id) or ""
        self.title = _s(self.title) or ""
        for attr in ("season", "episode"):
            val = getattr(self, attr)
            try:
                setattr(self, attr, int(val) if val not in (None, "") else None)
            except (TypeError, ValueError):
                setattr(self, attr, None)
        self.duration = _f(self.duration)


@dataclass
class Season:
    """موسم."""
    number: int
    name: Optional[str] = None
    episodes: List[Episode] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Series:
    """مسلسل مع مواسمه وحلقاته."""
    id: str
    name: str
    provider: Optional[str] = None
    source_id: Optional[str] = None
    source_name: Optional[str] = None
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    cover: Optional[str] = None
    description: Optional[str] = None
    genre: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    seasons: List[Season] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.id = _s(self.id) or ""
        self.name = _s(self.name) or ""
        self.rating = _f(self.rating)

    @property
    def episodes(self) -> List[Episode]:
        out: List[Episode] = []
        for s in self.seasons:
            out.extend(s.episodes)
        return out
