# -*- coding: utf-8 -*-
"""
طبقة استئناف المشاهدة (player.resume) فوق `storage.py` + `models.py`.

- توليد **مفاتيح ثابتة وواضحة** للعناصر: أفلام VOD، حلقات المسلسلات (موسم+حلقة)، عناصر M3U، قنوات.
- حساب **نسبة التقدم** + **الوقت المتبقي** + تحديد **قابلية الاستئناف** أو **الاكتمال**.
- خيارات واضحة: `resume` من آخر نقطة أو `restart` من البداية.
- حفظ/تحديث/حذف نقطة الاستئناف وفق `min_save_position_seconds` + الاكتمال (تفويض `Storage.save_resume`).

آمنة للخيوط عبر `Storage`. Python 3.8+.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Optional, Union

try:
    from ..redact import redact_url
    from ..models import ResumePoint
    from ..storage import Storage
    from ..providers.media import MediaItem, MediaKind
except ImportError:  # pragma: no cover
    from redact import redact_url  # type: ignore
    from models import ResumePoint  # type: ignore
    from storage import Storage  # type: ignore
    from providers.media import MediaItem, MediaKind  # type: ignore

__all__ = [
    "ResumeManager", "ResumeChoice", "ResumeMode",
    "key_for_movie", "key_for_episode", "key_for_m3u", "key_for_media_item",
]

ResumeMode = str  # "resume" | "restart"


def _norm(text: Any) -> str:
    return ("" if text is None else str(text)).strip()


def _url_identity(url: Any) -> str:
    """هوية رابط لمفتاح استئناف يُحفظ على القرص.

    رابط بلا أسرار يبقى مقروءاً (توافق المفاتيح القديمة)؛ رابط يحمل
    بيانات اعتماد/توكن (Xtream وغيره) يُستبدل ببصمة SHA-256 ثابتة حتى
    لا تُخزّن الأسرار في ملف الاستئناف.
    """
    text = _norm(url)
    if not text:
        return ""
    if redact_url(text) != text:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return "url-sha256:%s" % digest
    return text


def _seg(*parts: Any) -> str:
    return "|".join(_norm(p).replace("|", " ") for p in parts)


# ---------------------------------------------------------------------------
# مفاتيح ثابتة
# ---------------------------------------------------------------------------

def key_for_movie(source_id: Optional[str], external_id: Optional[str] = None,
                  url: Optional[str] = None, name: Optional[str] = None) -> str:
    identity = _norm(external_id) or _url_identity(url) or _norm(name).lower()
    return _seg("movie", source_id, identity)


def key_for_episode(source_id: Optional[str], series_id: Optional[str],
                    season: Optional[int], episode: Optional[int],
                    episode_id: Optional[str] = None, name: Optional[str] = None) -> str:
    season_s = "s%s" % (season if season is not None else "?")
    ep_s = "e%s" % (episode if episode is not None else "?")
    identity = _norm(episode_id) or _norm(name).lower()
    return _seg("episode", source_id, series_id, season_s + ep_s, identity)


def key_for_m3u(source_id: Optional[str], tvg_id: Optional[str] = None,
                url: Optional[str] = None, name: Optional[str] = None, group: Optional[str] = None) -> str:
    identity = _norm(tvg_id) or _url_identity(url) or _norm(name).lower()
    return _seg("m3u", source_id, group, identity)


def key_for_media_item(item: Union[MediaItem, str], **_: Any) -> str:
    """مفتاح من `MediaItem` (أو نص رابط)."""
    if isinstance(item, str):
        return _seg("m3u", None, _url_identity(item) or item)
    kind = item.kind
    sid = item.source_id
    if kind == MediaKind.EPISODE:
        return key_for_episode(sid, item.series_id, item.season, item.episode, item.id or item.stream_id, item.name)
    if kind == MediaKind.MOVIE:
        return key_for_movie(sid, item.stream_id or item.id, item.stream_url, item.name)
    if kind == MediaKind.SERIES:
        return _seg("series", sid, item.id or item.stream_id or item.name.lower())
    if kind in (MediaKind.LIVE, MediaKind.RADIO):
        return _seg(kind.value, sid, item.tvg_id or item.id or item.stream_id or item.name.lower())
    # M3U / غير معروف
    return key_for_m3u(sid, item.tvg_id, item.stream_url, item.name, item.group or item.category_name)


# ---------------------------------------------------------------------------
# نتيجة
# ---------------------------------------------------------------------------

@dataclass
class ResumeChoice:
    """خيارات الاستئناف لعنصر."""
    key: str
    has_resume: bool
    mode: ResumeMode                       # الافتراضي المقترح
    position_seconds: float = 0.0
    duration_seconds: Optional[float] = None
    progress: Optional[float] = None       # 0..1
    progress_percent: Optional[float] = None
    remaining_seconds: Optional[float] = None
    is_finished: bool = False
    resume_position_seconds: float = 0.0   # موضع `resume`
    restart_position_seconds: float = 0.0  # موضع `restart`
    name: Optional[str] = None
    updated_at: Optional[float] = None

    def to_dict(self) -> dict:
        return dict(self.__dict__)


# ---------------------------------------------------------------------------
# المدير
# ---------------------------------------------------------------------------

class ResumeManager:
    """إدارة الاستئناف فوق `Storage`."""

    def __init__(self, storage: Storage, *, min_save_position_seconds: float = 5.0,
                 finished_threshold: float = 0.98, trailing_seconds: float = 30.0,
                 restart_grace_seconds: float = 5.0) -> None:
        self.storage = storage
        self.min_save_position_seconds = float(min_save_position_seconds)
        self.finished_threshold = float(finished_threshold)
        self.trailing_seconds = float(trailing_seconds)
        self.restart_grace_seconds = float(restart_grace_seconds)

    # -- قراءة ---------------------------------------------------------
    def get(self, key: str) -> Optional[ResumePoint]:
        return self.storage.get_resume(key)

    def has_resume(self, key: str) -> bool:
        return self.storage.has_resume(key)

    def resume_position(self, key: str) -> Optional[float]:
        rp = self.get(key)
        return rp.position_seconds if rp else None

    def progress(self, key: str) -> Optional[float]:
        rp = self.get(key)
        return rp.progress if rp else None

    def remaining_seconds(self, key: str) -> Optional[float]:
        rp = self.get(key)
        return rp.remaining_seconds if rp else None

    def is_finished(self, key: str) -> bool:
        rp = self.get(key)
        return bool(rp and rp.is_finished(threshold=self.finished_threshold, trailing_seconds=self.trailing_seconds))

    def can_resume(self, key: str) -> bool:
        """قابل للاستئناف: توجد نقطة + لم تكتمل + موضع > grace."""
        rp = self.get(key)
        if not rp:
            return False
        if rp.is_finished(threshold=self.finished_threshold, trailing_seconds=self.trailing_seconds):
            return False
        return rp.position_seconds > self.restart_grace_seconds

    def choice(self, key: str, *, default_mode: ResumeMode = "resume") -> ResumeChoice:
        """بناء `ResumeChoice` (resume/restart)."""
        rp = self.get(key)
        if not rp:
            return ResumeChoice(key=key, has_resume=False, mode="restart",
                                resume_position_seconds=0.0, restart_position_seconds=0.0)
        finished = rp.is_finished(threshold=self.finished_threshold, trailing_seconds=self.trailing_seconds)
        can_resume = self.can_resume(key)
        mode = ("resume" if can_resume else "restart") if default_mode == "resume" else default_mode
        return ResumeChoice(
            key=key, has_resume=True, mode=mode,
            position_seconds=rp.position_seconds, duration_seconds=rp.duration_seconds,
            progress=rp.progress, progress_percent=rp.progress_percent, remaining_seconds=rp.remaining_seconds,
            is_finished=finished,
            resume_position_seconds=rp.position_seconds if can_resume else 0.0,
            restart_position_seconds=0.0,
            name=rp.name, updated_at=rp.updated_at,
        )

    def start_position(self, key: str, mode: ResumeMode = "resume") -> float:
        """موضع البدء: `resume` → آخر نقطة (أو 0)، `restart` → 0."""
        if mode == "restart":
            return 0.0
        if self.can_resume(key):
            return self.resume_position(key) or 0.0
        return 0.0

    # -- حفظ -----------------------------------------------------------
    def save(self, key: str, position_seconds: float, duration_seconds: Optional[float] = None,
             name: Optional[str] = None, kind: Optional[str] = None,
             source_id: Optional[str] = None, source_name: Optional[str] = None,
             extra: Optional[dict] = None, *, force: bool = False,
             min_save_position_seconds: Optional[float] = None,
             finished_threshold: Optional[float] = None) -> Optional[ResumePoint]:
        """حفظ/تحديث نقطة الاستئناف (يفوّض `Storage.save_resume`)."""
        return self.storage.save_resume(
            key, position_seconds, duration_seconds=duration_seconds, name=name, kind=kind,
            source_id=source_id, source_name=source_name, extra=extra, force=force,
            min_save_position_seconds=(self.min_save_position_seconds if min_save_position_seconds is None
                                       else min_save_position_seconds),
            finished_threshold=(self.finished_threshold if finished_threshold is None else finished_threshold),
        )

    def save_for_media_item(self, item: MediaItem, position_seconds: float,
                            duration_seconds: Optional[float] = None, **kw: Any) -> Optional[ResumePoint]:
        key = key_for_media_item(item)
        return self.save(key, position_seconds, duration_seconds=duration_seconds, name=item.name,
                         kind=item.kind.value, source_id=item.source_id, source_name=item.source_name, **kw)

    def mark_finished(self, key: str) -> bool:
        """تحديد الاكتمال → حذف نقطة الاستئناف."""
        return self.clear(key)

    def clear(self, key: str) -> bool:
        return self.storage.clear_resume(key)

    def list_resume(self, limit: Optional[int] = None, kind: Optional[str] = None):
        return self.storage.list_resume(limit=limit, kind=kind)
