# -*- coding: utf-8 -*-
"""
وحدة التخزين الأساسية (storage): **المفضلة** + **سجل الاستئناف**.

* تخزين JSON منظم على القرص (`favorites.json`، `resume.json`).
* **آمنة للخيوط** (thread-safe) عبر `threading.RLock` — طلبات الشبكة تعمل
  في خيوط منفصلة على Enigma2.
* **كتابة ذرّية**: الكتابة لملف مؤقت ثم `os.replace` لتفادي تلف الملف عند الانقطاع.
* معالجة ملفات JSON التالفة دون فقدان البيانات: يُنشأ نسخة `.corrupt.bak`
  ولا يُستبدَل الملف الأصلي صامتاً.
* سياسة الاستئناف: لا يُحفظ تقدّم أقل من `min_save_position_seconds`
  (إلا بالفرض `force`)، ويمكن اكتشاف العناصر المكتملة.

لا توجد تبعيات خارجية؛ متوافق مع Python 3.8+.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from typing import Any, Dict, List, Optional, Union

try:
    from .models import Favorite, FavoriteKind, ResumePoint, utc_now
except ImportError:  # pragma: no cover
    from models import Favorite, FavoriteKind, ResumePoint, utc_now  # type: ignore

__all__ = ["Storage", "FavoriteKind", "get_writable_data_dir"]

PathLike = Union[str, os.PathLike]


DATA_DIR_ENV = "MULTIPORTALPLAYER_DATA_DIR"
DEFAULT_ETC_DATA_DIR = "/etc/enigma2/MultiPortalPlayer"
FALLBACK_TMP_DATA_DIR = "/tmp/MultiPortalPlayer"


def get_writable_data_dir(create: bool = True) -> str:
    """
    مسار بيانات **قابل للكتابة** لـ Enigma2/OpenATV، وليس مساراً نسبياً `.`.

    الترتيب: `MULTIPORTALPLAYER_DATA_DIR` → `/etc/enigma2/MultiPortalPlayer`
    → `/tmp/MultiPortalPlayer`. يُنشأ المجلد عند `create=True`؛ وإن تعذر
    الكتابة في مسار يُجرّب المسار التالي. الأخطاء تُجمع وتُرفع إن لم ينجح أي مسار.
    """
    env_dir = os.environ.get(DATA_DIR_ENV, "").strip()
    candidates = []
    if env_dir:
        candidates.append(os.path.expanduser(env_dir))
    candidates.extend([DEFAULT_ETC_DATA_DIR, FALLBACK_TMP_DATA_DIR])

    errors = []
    seen = set()
    for candidate in candidates:
        path = os.path.abspath(os.path.expanduser(candidate))
        if path in seen:
            continue
        seen.add(path)
        try:
            if create:
                os.makedirs(path, exist_ok=True)
            if os.access(path, os.W_OK):
                return path
            # `os.access` قد يكون غير كافٍ (root/CIFS)؛ اختبر كتابة فعلية.
            probe = os.path.join(path, ".write_probe_%d" % threading.get_ident())
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            try:
                os.unlink(probe)   # حذف ملف probe مؤقت أنشأه هذا التطبيق فقط
            except OSError as cleanup_exc:
                errors.append("%s: probe cleanup %s" % (path, cleanup_exc))
            return path
        except Exception as exc:  # noqa: BLE001
            errors.append("%s: %s" % (path, exc))
    raise OSError("No writable MultiPortalPlayer data directory. Tried: %s; errors=%s" % (candidates, "; ".join(errors)))


def _atomic_write_json(path: str, obj: Any) -> None:
    """كتابة JSON ذرّية: ملف مؤقت + fsync + os.replace."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, threading.get_ident())
    data = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)
    # 0600: قد تحتوي المفضلة/الاستئناف روابط ببيانات اعتماد
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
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


def _read_json_file(path: str, backup_corrupt: bool = True) -> Any:
    """قراءة ملف JSON؛ عند التلف يُعاد None وتُنشأ نسخة احتياطية دون حذف الأصل."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (ValueError, OSError):
        if backup_corrupt:
            try:
                shutil.copy2(path, path + ".corrupt.bak")
            except OSError:
                pass
        return None


class Storage:
    """مخزن المفضلة والاستئناف على القرص."""

    def __init__(self, storage_dir: PathLike,
                 favorites_filename: str = "favorites.json",
                 resume_filename: str = "resume.json") -> None:
        self.storage_dir = os.fspath(storage_dir)
        os.makedirs(self.storage_dir, exist_ok=True)
        self.favorites_path = os.path.join(self.storage_dir, favorites_filename)
        self.resume_path = os.path.join(self.storage_dir, resume_filename)
        self._lock = threading.RLock()
        self._favorites: Dict[str, Dict[str, Any]] = {}
        self._resume: Dict[str, Dict[str, Any]] = {}
        self._load_all()

    # ------------------------------------------------------------------
    # تحميل/حفظ
    # ------------------------------------------------------------------
    def _load_all(self) -> None:
        with self._lock:
            self._favorites = self._load_map(self.favorites_path)
            self._resume = self._load_map(self.resume_path)

    @staticmethod
    def _load_map(path: str) -> Dict[str, Dict[str, Any]]:
        data = _read_json_file(path)
        if data is None:
            return {}
        # الصيغة المدعومة: قائمة [...] أو قاموس {key: obj} أو {"items":[...]}
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = data["items"]
        if isinstance(data, list):
            out: Dict[str, Dict[str, Any]] = {}
            for item in data:
                if not isinstance(item, dict):
                    continue
                key = item.get("key") or item.get("id")
                if key:
                    out[str(key)] = item
            return out
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
        return {}

    def _save_favorites(self) -> None:
        _atomic_write_json(self.favorites_path, list(self._favorites.values()))

    def _save_resume(self) -> None:
        _atomic_write_json(self.resume_path, list(self._resume.values()))

    def reload(self) -> None:
        """إعادة تحميل من القرص."""
        self._load_all()

    # ==================================================================
    # المفضلة (Favorites)
    # ==================================================================
    def add_favorite(self, favorite: Favorite) -> Favorite:
        """إضافة/تحديث مفضّلة (بالمفتاح الفريد)."""
        with self._lock:
            existing = self._favorites.get(favorite.key)
            if existing:
                # حافظ على المعرّف ووقت الإضافة الأصليين عند التحديث بنفس المفتاح
                favorite.added_at = existing.get("added_at", favorite.added_at)
                if existing.get("id"):
                    favorite.id = existing["id"]
            self._favorites[favorite.key] = favorite.to_dict()
            self._save_favorites()
            return favorite

    def add_favorite_item(self, *, kind: str, name: str, key: Optional[str] = None,
                          source_id: Optional[str] = None, source_name: Optional[str] = None,
                          external_id: Optional[str] = None, url: Optional[str] = None,
                          logo: Optional[str] = None, group: Optional[str] = None,
                          extra: Optional[Dict[str, Any]] = None) -> Favorite:
        """واجهة سريعة لإنشاء وإضافة مفضّلة."""
        fav = Favorite(
            id="",
            key=key or Favorite.make_key(kind, source_id, external_id, url, name),
            kind=kind or FavoriteKind.CHANNEL,
            name=name,
            source_id=source_id,
            source_name=source_name,
            external_id=external_id,
            url=url,
            logo=logo,
            group=group,
            extra=extra or {},
        )
        return self.add_favorite(fav)

    def remove_favorite(self, key: str) -> bool:
        """إزالة مفضّلة بالمفتاح. يُعاد True إن حُذفت."""
        with self._lock:
            if key in self._favorites:
                del self._favorites[key]
                self._save_favorites()
                return True
            return False

    def remove_favorite_by_id(self, favorite_id: str) -> bool:
        """إزالة مفضّلة بمعرّف `id`."""
        with self._lock:
            for k, v in list(self._favorites.items()):
                if v.get("id") == favorite_id:
                    del self._favorites[k]
                    self._save_favorites()
                    return True
            return False

    def is_favorite(self, key: str) -> bool:
        with self._lock:
            return key in self._favorites

    def toggle_favorite(self, favorite: Favorite) -> bool:
        """تبديل حالة المفضّلة. يُعاد الحالة الجديدة (True=مضافة)."""
        with self._lock:
            if self.is_favorite(favorite.key):
                self.remove_favorite(favorite.key)
                return False
            self.add_favorite(favorite)
            return True

    def get_favorite(self, key: str) -> Optional[Favorite]:
        with self._lock:
            data = self._favorites.get(key)
            return Favorite.from_dict(data) if data else None

    def list_favorites(self, kind: Optional[str] = None,
                       source_id: Optional[str] = None) -> List[Favorite]:
        """قائمة المفضلة (فلترة اختيارية بالنوع/المصدر)، الأحدث أولاً."""
        with self._lock:
            items = [Favorite.from_dict(v) for v in self._favorites.values()]
        if kind is not None:
            items = [f for f in items if f.kind == kind]
        if source_id is not None:
            items = [f for f in items if f.source_id == source_id]
        items.sort(key=lambda f: f.added_at, reverse=True)
        return items

    def clear_favorites(self) -> None:
        with self._lock:
            self._favorites.clear()
            self._save_favorites()

    # ==================================================================
    # الاستئناف (Resume Playback)
    # ==================================================================
    def save_resume(self, key: str, position_seconds: float,
                    duration_seconds: Optional[float] = None,
                    name: Optional[str] = None, kind: Optional[str] = None,
                    source_id: Optional[str] = None, source_name: Optional[str] = None,
                    extra: Optional[Dict[str, Any]] = None,
                    min_save_position_seconds: float = 5.0,
                    force: bool = False,
                    finished_threshold: float = 0.98) -> Optional[ResumePoint]:
        """
        حفظ نقطة استئناف.

        * إن كان الموضع أقل من `min_save_position_seconds` ولم يُفرض `force`،
          يُحذف أي نقطة سابقة لنفس المفتاح (اعتباراً أنه لم تبدأ المشاهدة) ويُعاد None.
        * إن اكتملت المشاهدة (نسبة >= `finished_threshold`) تُحذف نقطة الاستئناف
          لأن لا حاجة للاستئناف، ويُعاد None.
        """
        try:
            position = max(0.0, float(position_seconds))
        except (TypeError, ValueError):
            position = 0.0

        with self._lock:
            if not force and position < min_save_position_seconds:
                # لم تبدأ المشاهدة فعلياً → نظّف أي نقطة قديمة
                if key in self._resume:
                    del self._resume[key]
                    self._save_resume()
                return None

            point = ResumePoint(
                key=key,
                position_seconds=position,
                duration_seconds=duration_seconds,
                name=name,
                kind=kind,
                source_id=source_id,
                source_name=source_name,
                updated_at=utc_now(),
                extra=extra or {},
            )

            if point.progress is not None and point.progress >= finished_threshold:
                # اكتملت → لا نحتاج استئنافاً
                if key in self._resume:
                    del self._resume[key]
                    self._save_resume()
                return None

            self._resume[key] = point.to_dict()
            self._save_resume()
            return point

    def get_resume(self, key: str) -> Optional[ResumePoint]:
        with self._lock:
            data = self._resume.get(key)
            return ResumePoint.from_dict(data) if data else None

    def has_resume(self, key: str) -> bool:
        with self._lock:
            return key in self._resume

    def clear_resume(self, key: str) -> bool:
        with self._lock:
            if key in self._resume:
                del self._resume[key]
                self._save_resume()
                return True
            return False

    def list_resume(self, limit: Optional[int] = None,
                    kind: Optional[str] = None) -> List[ResumePoint]:
        """قائمة نقاط الاستئناف، الأحدث تحديثاً أولاً ("متابعة المشاهدة")."""
        with self._lock:
            items = [ResumePoint.from_dict(v) for v in self._resume.values()]
        if kind is not None:
            items = [r for r in items if r.kind == kind]
        items.sort(key=lambda r: r.updated_at, reverse=True)
        if limit is not None:
            items = items[:limit]
        return items

    def clear_all_resume(self) -> None:
        with self._lock:
            self._resume.clear()
            self._save_resume()

    # ------------------------------------------------------------------
    # تصدير/نسخ احتياطي (اختياري)
    # ------------------------------------------------------------------
    def export_json(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "favorites": list(self._favorites.values()),
                "resume": list(self._resume.values()),
            }
