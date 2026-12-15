# -*- coding: utf-8 -*-
"""
شاشة البوابات والمصادر (ui.portals_screen) — FHD.

- تحميل المصادر من مجلد `sources/` ومن مجلد البيانات نفسه
  (`sources.txt`/`accounts.txt`/`portals.txt`/`xtream.txt`/`stalker.txt`).
- YELLOW: إعادة الاستيراد/التحميل مع عرض العدد، وإنشاء قالب
  `accounts.example.txt` (لا يُستورد أبداً) إن لم توجد ملفات مصادر.
- القائمة وINFO: `safe_url_label` فقط، لا رابط كامل ولا أسرار.
- GREEN: بحث بالاسم داخل المصادر. RED: مفضلة مع رسالة أُضيفت/أُزيلت.
- OK: يفتح MediaScreen فوراً بحالة تحميل لأي نوع مصدر؛ التحميل نفسه
  في خيط منفصل داخل MediaScreen.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple
import os

try:
    from ..models import Favorite, FavoriteKind, Source
    from ..config_loader import load_sources
    from ..storage import Storage, get_writable_data_dir
    from ..m3u_auto import ARABIC_M3U_URL, arabic_m3u_source
    from ..player.resume import ResumeManager
    from ..redact import mask_secret, redact_text, safe_url_label
    from .base_screen import SafeScreen, _set_component_text, stop_unmanaged_playback
    from .crash_logger import append_log, log_exception
except ImportError:  # pragma: no cover
    from models import Favorite, FavoriteKind, Source  # type: ignore
    from config_loader import load_sources  # type: ignore
    from storage import Storage, get_writable_data_dir  # type: ignore
    from m3u_auto import ARABIC_M3U_URL, arabic_m3u_source  # type: ignore
    from player.resume import ResumeManager  # type: ignore
    from redact import mask_secret, redact_text, safe_url_label  # type: ignore
    from ui.base_screen import SafeScreen, _set_component_text, stop_unmanaged_playback  # type: ignore
    from ui.crash_logger import append_log, log_exception  # type: ignore

SKIN_NAME = "portal_fhd.xml"

# ملفات تُقرأ من مجلد البيانات نفسه (إضافة إلى مجلد sources/)
DATA_DIR_SOURCE_FILES = ("sources.txt", "accounts.txt", "portals.txt",
                         "xtream.txt", "stalker.txt", "imported_source.txt")
_EXAMPLE_TEMPLATE_NAME = "accounts.example.txt"
_SOURCE_EXTENSIONS = (".json", ".txt", ".list", ".src", ".cfg", ".conf", ".m3u", ".m3u8")
# ملفات لا تُستورد كمصادر أبداً
_NEVER_IMPORT = {_EXAMPLE_TEMPLATE_NAME, "subdl_key.txt", "imported.m3u"}

_EXAMPLE_TEMPLATE = """\
# ============================================================
#  MultiPortalPlayer — قالب حسابات (مثال فقط، لا يُستورد أبداً)
#  انسخ هذا الملف باسم accounts.txt في مجلد البيانات نفسه،
#  ثم عدّل الأسطر أدناه (أزل # من أول السطر) وضع بياناتك.
#  سطر واحد = مصدر واحد. التعليقات تبدأ بـ #.
# ============================================================
#
# --- Xtream Codes ---
# name=خادمي, type=xtream, server=http://your-xtream.example:8080, username=USERNAME, password=PASSWORD
#
# --- Stalker / Ministra ---
# name=بوابتي, type=stalker, portal=http://your-portal.example/c, mac=00:1A:79:XX:XX:XX
#
# --- M3U ---
# name=قائمتي, type=m3u, url=http://your-server.example/playlist.m3u8
"""


class PortalScreen(SafeScreen):
    """شاشة البوابات والمصادر."""

    skin_name = SKIN_NAME
    title_text = "MultiPortalKadripro"

    def __init__(self, session: Any = None, *, sources_dir: Optional[str] = None,
                 data_dir: Optional[str] = None,
                 storage: Optional[Storage] = None, sources: Optional[List[Source]] = None,
                 provider_factory: Optional[Callable[..., Any]] = None,
                 executor: Any = None, **kwargs: Any) -> None:
        super().__init__(session, title="MultiPortalKadripro", **kwargs)
        self.provider_factory = provider_factory
        self.executor = executor
        self.search_text = ""
        self.last_info = ""
        self.last_media_screen: Any = None
        self._source_files_found = 0
        if data_dir is None and sources_dir:
            # sources_dir تقليدياً <data>/sources؛ مجلد البيانات هو الأب
            data_dir = os.path.dirname(os.path.abspath(sources_dir)) \
                if os.path.basename(os.path.abspath(sources_dir)) == "sources" \
                else os.path.abspath(sources_dir)
        if data_dir is None:
            try:
                data_dir = get_writable_data_dir()
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen data_dir", exc)
                data_dir = None
        self.data_dir = data_dir
        if sources_dir is None and data_dir:
            sources_dir = os.path.join(data_dir, "sources")
            try:
                os.makedirs(sources_dir, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen sources_dir", exc)
        self.source_list_dir = sources_dir
        if storage is None:
            try:
                storage = Storage(data_dir or get_writable_data_dir())
            except Exception as exc:  # noqa: BLE001
                trace = log_exception("PortalScreen default storage", exc)
                try:
                    from .crash_logger import show_error_message
                    show_error_message(session, "PortalScreen default storage", trace)
                except Exception as msg_exc:  # noqa: BLE001
                    log_exception("PortalScreen storage MessageBox", msg_exc)
        self.storage = storage
        if sources is None:
            try:
                loaded, _files = self.collect_sources()
                self.source_list = _merge_builtin_sources(loaded)
            except Exception as exc:  # noqa: BLE001
                log_exception("PortalScreen load_sources", exc)
                self.source_list = _merge_builtin_sources([])
        else:
            self.source_list = list(sources)
        self.set_title("MultiPortalKadripro")
        self.refresh()
        self._play_startup_channel()

    # ------------------------------------------------------------------
    # تحميل المصادر من القرص
    # ------------------------------------------------------------------
    def _play_startup_channel(self) -> None:
        """تشغيل قناة البداية تلقائياً عند فتح التطبيق إن عُيّنت."""
        try:
            from ..local_edits import load_edits
        except ImportError:
            from local_edits import load_edits  # type: ignore
        startup = load_edits(self.data_dir).get("startup_channel") or {}
        if not startup.get("stream_url"):
            return
        if not _session_can_open(getattr(self, "session", None)):
            return
        try:
            from ..providers.media import MediaItem, MediaKind
            from .media_screen import MediaScreen
        except ImportError:  # pragma: no cover
            from providers.media import MediaItem, MediaKind  # type: ignore
            from ui.media_screen import MediaScreen  # type: ignore
        item = MediaItem(id=str(startup.get("id") or "startup"),
                         name=startup.get("name") or "قناة البداية",
                         kind=MediaKind.LIVE,
                         stream_url=startup.get("stream_url"))
        screen = _open_session(self.session, MediaScreen, items=[item],
                               title=item.name, storage=self.storage,
                               data_dir=self.data_dir)
        play = getattr(screen, "play_item", None)
        if callable(play):
            play(item)

    def collect_sources(self) -> Tuple[List[Source], int]:
        """مصادر من مجلد البيانات (الملفات المسماة) + مجلد sources/.

        يعيد (المصادر، عدد ملفات المصادر الموجودة). `accounts.example.txt`
        و`subdl_key.txt` لا يُستوردان أبداً.
        """
        found: List[Source] = []
        files_seen = set()
        file_count = 0

        def _load_file(path: str) -> None:
            nonlocal file_count
            real = os.path.abspath(path)
            if real in files_seen:
                return
            files_seen.add(real)
            file_count += 1
            try:
                found.extend(load_sources(real))
                # تصفية ذكية: حسابات مخلوطة بنص غير منظم في نفس الملف
                try:
                    try:
                        from ..account_tools import smart_extract
                    except ImportError:
                        from account_tools import smart_extract  # type: ignore
                    with open(real, encoding="utf-8", errors="ignore") as fh:
                        smart, _report = smart_extract(fh.read())
                    found.extend(smart)
                except Exception as smart_exc:  # noqa: BLE001
                    log_exception('smart_extract', smart_exc)
            except Exception as exc:  # noqa: BLE001 - ملف تالف لا يوقف البقية
                log_exception("PortalScreen load source file %s" % os.path.basename(real), exc)

        named_bases = []
        for base in (self.data_dir, self.source_list_dir,
                     os.path.dirname(self.source_list_dir) if self.source_list_dir else None):
            if base and base not in named_bases:
                named_bases.append(base)
        for base in named_bases:
            for name in DATA_DIR_SOURCE_FILES:
                path = os.path.join(base, name)
                if os.path.isfile(path):
                    _load_file(path)

        scan_dirs = []
        for directory in (self.source_list_dir,
                          os.path.join(self.data_dir, "sources") if self.data_dir else None):
            if directory and directory not in scan_dirs:
                scan_dirs.append(directory)
        for directory in scan_dirs:
            if not directory or not os.path.isdir(directory):
                continue
            for entry in sorted(os.listdir(directory)):
                low = entry.lower()
                if low in _NEVER_IMPORT or ".example." in low:
                    continue
                if not low.endswith(_SOURCE_EXTENSIONS):
                    continue
                path = os.path.join(directory, entry)
                if os.path.isfile(path):
                    _load_file(path)

        self._source_files_found = file_count
        return _deduplicate(found), file_count

    def load_sources(self) -> List[Source]:
        """إعادة تحميل المصادر من القرص (+ المصدر المدمج)."""
        loaded, _files = self.collect_sources()
        self.source_list = _merge_builtin_sources(loaded)
        return list(self.source_list)

    def set_sources(self, sources: List[Source]) -> None:
        self.source_list = _merge_builtin_sources(list(sources))
        self.refresh()

    def import_sources(self, show_message: bool = True,
                       check: bool = True) -> Dict[str, Any]:
        """YELLOW: إعادة الاستيراد من القرص + رسالة بالعدد (+ قالب عند الحاجة)."""
        loaded, file_count = self.collect_sources()
        self.source_list = _merge_builtin_sources(loaded)
        template_path = None
        if file_count == 0:
            template_path = self._create_example_template()
        message = "تم استيراد %d مصدراً من %d ملف (المجموع %d)" % (
            len(loaded), file_count, len(self.source_list))
        if template_path:
            message += ("\nلا ملفات مصادر بعد؛ أُنشئ قالب %s\n"
                        "انسخه باسم accounts.txt وعدّله ثم اضغط YELLOW"
                        % template_path)
        if show_message:
            self.show_message("استيراد المصادر", message)
        else:
            self.last_message = message
        self.refresh()
        if check:
            self.check_accounts()
        return {"imported": len(loaded), "files": file_count,
                "total": len(self.source_list), "template": template_path,
                "message": self.last_message}

    def _account_status_path(self) -> Optional[str]:
        return os.path.join(self.data_dir, "account_status.json") if self.data_dir else None

    def _load_account_status(self) -> Dict[str, Any]:
        path = self._account_status_path()
        if not path:
            return {}
        try:
            import json as _json
            with open(path, encoding="utf-8") as fh:
                data = _json.load(fh)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_account_status(self, status: Dict[str, Any]) -> None:
        path = self._account_status_path()
        if not path:
            return
        try:
            import json as _json
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                _json.dump(status, fh, ensure_ascii=False)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen save account status", exc)

    def _set_progress(self, done: int, total: int, label: str) -> None:
        """شريط تقدم موحد: عدّاد + نسبة + شريط أخضر يمتلئ."""
        if getattr(self, "_progress_cancel", False):
            return  # تحديث متأخر بعد الإلغاء يُهمل
        self._progress = (done, total, label)
        pct = int(done * 100 / total) if total else 100
        if total and done >= total:
            self.last_message = "انتهى الفحص: %d حساباً" % total
        else:
            self.last_message = "%s: %d من %d (%d%%) — EXIT للإلغاء" % (
                label, done, total, pct)
        _set_component_text(self, "status", self.last_message)
        try:
            comp = self.get("progress_fill")
            instance = getattr(comp, "instance", None)
            if instance is not None:
                from enigma import eSize  # type: ignore
                instance.resize(eSize(int(1840 * pct / 100), 14))
                instance.show()
        except Exception as exc:  # noqa: BLE001
            log_exception("progress bar", exc)

    def _clear_progress(self) -> None:
        self._progress = None
        self._progress_cancel = False
        try:
            comp = self.get("progress_fill")
            instance = getattr(comp, "instance", None)
            if instance is not None:
                instance.hide()
        except Exception as exc:  # noqa: BLE001
            log_exception("progress clear", exc)

    def _run_check(self, targets, label, on_done) -> None:
        """فحص حسابات مع شريط تقدم وإلغاء بـEXIT."""
        self._progress_cancel = False
        self._set_progress(0, len(targets), label)
        def work():
            try:
                from ..account_tools import check_source_expiry
            except ImportError:
                from account_tools import check_source_expiry  # type: ignore
            status = self._load_account_status()
            # فحص متوازٍ: 8 حسابات معاً بدل واحد بعد واحد.
            from concurrent.futures import ThreadPoolExecutor, as_completed
            done = 0
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {pool.submit(check_source_expiry, src): src
                           for src in targets}
                for future in as_completed(futures):
                    if getattr(self, "_progress_cancel", False):
                        for pending in futures:
                            pending.cancel()
                        break
                    src = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:  # noqa: BLE001
                        result = {"ok": False, "error": str(exc)}
                    old = status.get(str(src.id)) or {}
                    if result.get("ok") and not result.get("expires_at") \
                            and old.get("expires_at"):
                        result["expires_at"] = old["expires_at"]
                    status[str(src.id)] = result
                    done += 1
                    self.enqueue_ui(
                        lambda done=done: self._set_progress(
                            done, len(targets), label))
            return status
        def done(result, exc):
            cancelled = getattr(self, "_progress_cancel", False)
            self._clear_progress()
            on_done(result, exc, cancelled)
        self.run_background(work, done, executor=self.executor)

    def check_accounts(self, targets: Optional[List[Source]] = None) -> None:
        """فحص صلاحية الحسابات الظاهرة فقط في الخلفية وحفظ النتائج."""
        if targets is None:
            targets = [s for s in self.visible_sources(ignore_search=True)
                       if _source_type_name(s) in ("xtream", "stalker")]
        else:
            targets = [s for s in targets
                       if _source_type_name(s) in ("xtream", "stalker")]
        if not targets:
            return
        def on_done(result, exc, cancelled):
            if exc is None and isinstance(result, dict):
                self._save_account_status(result)
                self.last_message = ("تم إلغاء الفحص" if cancelled
                                     else "انتهى الفحص: %d حساباً"
                                     % len(targets))
            self.refresh()
        self._run_check(targets, "جارٍ فحص الحسابات", on_done)

    def _create_example_template(self) -> Optional[str]:
        if not self.data_dir:
            return None
        path = os.path.join(self.data_dir, _EXAMPLE_TEMPLATE_NAME)
        if os.path.exists(path):
            return path
        try:
            os.makedirs(self.data_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_EXAMPLE_TEMPLATE)
            return path
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen example template", exc)
            return None

    # ------------------------------------------------------------------
    # بحث بالاسم
    # ------------------------------------------------------------------
    def set_search(self, text: str) -> Dict[str, Any]:
        self.search_text = (text or "").strip()
        self.reset_selection()
        self.refresh()
        return self.model

    def visible_sources(self, ignore_search: bool = False) -> List[Source]:
        try:
            from ..local_edits import load_edits
        except ImportError:
            from local_edits import load_edits  # type: ignore
        edits = load_edits(self.data_dir)
        result = []
        for s in self.source_list:
            edit = edits.get("source|%s" % s.id) or {}
            if edit.get("hidden"):
                continue
            if edit.get("name"):
                s.name = edit["name"]
            result.append(s)
        if getattr(self, "_fav_accounts_only", False) and self.storage:
            fav_ids = {str(f.source_id) for f in self.storage.list_favorites()
                       if f.kind == "portal"}
            result = [s for s in result if str(s.id) in fav_ids]
        if ignore_search or not self.search_text:
            return result
        needle = self.search_text.lower()
        return [s for s in result if needle in (s.name or "").lower()]

    def _set_sources_hidden(self, sources: List[Source], hidden: bool) -> int:
        """إخفاء/إظهار مجموعة مصادر محلياً دفعة واحدة."""
        unique = []
        seen = set()
        for src in sources:
            key = str(src.id)
            if key not in seen:
                seen.add(key)
                unique.append(src)
        if not unique:
            return 0
        try:
            from ..local_edits import save_edits
        except ImportError:
            from local_edits import save_edits  # type: ignore
        save_edits(self.data_dir,
                   {"source|%s" % src.id: {"hidden": hidden}
                    for src in unique})
        return len(unique)

    def _select_source(self, source_id: Any) -> bool:
        for index, src in enumerate(self.visible_sources()):
            if str(src.id) == str(source_id):
                self._selected_index = index
                return True
        return False

    @staticmethod
    def _is_invalid_account(status: Any, now: Optional[float] = None) -> bool:
        """غير صالح = فشل الدخول، أو بلا تاريخ صلاحية، أو منتهٍ."""
        if not isinstance(status, dict) or not status:
            return False
        if not status.get("ok"):
            return True
        expires = status.get("expires_at")
        if not expires:
            return True
        try:
            import time as _time
            return float(expires) <= (now if now is not None else _time.time())
        except (TypeError, ValueError):
            return True

    def _apply_delete_invalid(self, status: Dict[str, Any]) -> int:
        targets = [src for src in self.visible_sources(ignore_search=True)
                   if _source_type_name(src) in ("xtream", "stalker")
                   and self._is_invalid_account(status.get(str(src.id)))]
        return self._set_sources_hidden(targets, True)

    def _delete_invalid_accounts(self) -> Any:
        """فحص الحسابات الظاهرة الآن ثم حذف غير الصالح منها فعلاً."""
        targets = [src for src in self.visible_sources(ignore_search=True)
                   if _source_type_name(src) in ("xtream", "stalker")]
        if not targets:
            self.last_message = "لا حسابات Xtream/Stalker ظاهرة لحذف غير الصالح منها"
            self.refresh()
            return self.model
        def on_done(result, exc, cancelled):
            if cancelled:
                if isinstance(result, dict):
                    self._save_account_status(result)
                self.last_message = "أُلغي الفحص؛ لم يُحذف شيء"
                self.refresh()
                return
            if exc is not None or not isinstance(result, dict):
                self.last_message = "تعذّر فحص الحسابات؛ لم يُحذف شيء"
                self.refresh()
                return
            self._save_account_status(result)
            count = self._apply_delete_invalid(result)
            remaining = len([src for src in
                             self.visible_sources(ignore_search=True)
                             if _source_type_name(src)
                             in ("xtream", "stalker")])
            self.last_message = ("حُذف %d حساباً غير صالح من القائمة "
                                 "(بقي %d حساباً)" % (count, remaining))
            self.reset_selection()
            self.refresh()
        self._run_check(targets, "فحص لحذف غير الصالح", on_done)
        return self.model

    # ------------------------------------------------------------------
    # نموذج/عرض (بلا أسرار)
    # ------------------------------------------------------------------
    def source_stats(self) -> Dict[str, int]:
        """إحصائيات الظاهر في القائمة حسب النوع، للشريط العلوي."""
        stats = {"xtream": 0, "stalker": 0, "m3u": 0, "total": 0}
        for src in self.visible_sources(ignore_search=True):
            kind = _source_type_name(src)
            if kind in stats:
                stats[kind] += 1
            stats["total"] += 1
        return stats

    def build_model(self) -> Dict[str, Any]:
        try:
            favorites = self.storage.list_favorites(kind="portal") if self.storage else []
            visible = self.visible_sources()
            return {
                "title": "MultiPortalKadripro",
                "sources": self._numbered_rows(visible),
                "stats": self.source_stats(),
                "source_count": len(visible),
                "total_source_count": len(self.source_list),
                "search": self.search_text,
                "favorites": [{"name": f.name, "kind": f.kind,
                               "source_name": f.source_name,
                               "url": safe_url_label(f.url)} for f in favorites],
                "message": self.last_message,
                "data_dir": self.data_dir,
                "sources_dir": self.source_list_dir,
                "actions": ["open", "favorites", "search", "import", "subtitles", "about"],
            }
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.build_model", exc)
            return {"title": "MultiPortalKadripro", "sources": [], "source_count": 0,
                    "total_source_count": 0, "favorites": [], "actions": [],
                    "error": redact_text(str(exc))}

    def _numbered_rows(self, visible: list) -> list:
        """ترقيم الحسابات متشابهة الاسم لتمييزها."""
        status = self._load_account_status()
        counts: Dict[str, int] = {}
        for s in visible:
            counts[s.name] = counts.get(s.name, 0) + 1
        seen: Dict[str, int] = {}
        rows = []
        for s in visible:
            row = _source_row(s, self._is_favorite(s), status.get(str(s.id)))
            if counts.get(s.name, 0) > 1:
                seen[s.name] = seen.get(s.name, 0) + 1
                row["name"] = "%s #%d" % (s.name, seen[s.name])
            rows.append(row)
        return rows

    def _on_close(self) -> None:
        """الخروج النهائي: إيقاف خدمة بدأتها الإضافة بلا MoviePlayer واستعادة السابقة."""
        stop_unmanaged_playback(getattr(self, "session", None))

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        try:
            if not getattr(self, "_last_account_applied", False):
                self._last_account_applied = True
                try:
                    from ..local_edits import load_edits
                except ImportError:
                    from local_edits import load_edits  # type: ignore
                last = (load_edits(self.data_dir).get("last_account") or {}).get("id")
                for index, s in enumerate(self.visible_sources()):
                    if str(s.id) == str(last):
                        self._selected_index = index
                        break
            self.model = self.build_model()
            rows = list(self.model["sources"])
            if not rows:
                rows = [{"name": "لا مصادر — ضع accounts.txt في مجلد البيانات واضغط YELLOW",
                         "type": "Info", "url": "", "id": "info"}]
                self.model["empty_source_placeholder"] = True
            self.set_items(rows)
            _set_component_text(self, "title", "MultiPortalKadripro")
            status = self.last_message
            if self.search_text:
                status = "بحث: %s (%d)" % (self.search_text, len(self.visible_sources()))
            _set_component_text(self, "status", status)
            stats = self.model.get("stats") or {}
            _set_component_text(self, "stats_xtream",
                                "Xtream: %d" % stats.get("xtream", 0))
            _set_component_text(self, "stats_stalker",
                                "Stalker: %d" % stats.get("stalker", 0))
            _set_component_text(self, "stats_m3u",
                                "M3U: %d" % stats.get("m3u", 0))
            _set_component_text(self, "stats_total",
                                "المجموع: %d" % stats.get("total", 0))
            self._update_selected_line()
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.refresh", exc)
            self.model = {"title": "MultiPortalKadripro", "sources": [], "source_count": 0,
                          "error": redact_text(str(exc))}
            try:
                self.set_items([{"name": "MultiPortalKadripro", "type": "Error", "url": ""}])
            except Exception as list_exc:  # noqa: BLE001
                log_exception("PortalScreen.refresh fallback list", list_exc)
            return self.model

    def _is_favorite(self, source: Source) -> bool:
        if not self.storage:
            return False
        try:
            return bool(self.storage.is_favorite("portal|%s" % source.id))
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen._is_favorite", exc)
            return False

    def toggle_portal_favorite(self, source: Source) -> bool:
        """تبديل مفضلة مصدر؛ يعيد الحالة الجديدة (True = أُضيفت)."""
        if not self.storage:
            return False
        fav = Favorite(id="", key="portal|%s" % source.id, kind=FavoriteKind.PORTAL,
                       name=source.name, source_id=source.id, source_name=source.name,
                       url=safe_url_label(source.url) or None)  # لا أسرار في التخزين
        return bool(self.storage.toggle_favorite(fav))

    def current_source(self) -> Optional[Source]:
        """المصدر المحدد بفهرسنا الخاص أولاً لا تحديد MenuList الداخلي."""
        try:
            visible = self.visible_sources()
            if not visible:
                return None
            index = max(0, min(self.selected_index, len(visible) - 1))
            return visible[index]
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.current_source", exc)
            return None

    # --- ActionMap handlers ------------------------------------------
    def key_cancel(self) -> Any:
        if getattr(self, "_progress", None):
            # إلغاء فوري من جهة الواجهة: لا انتظار لانتهاء فحص
            # الحساب الجاري في الخلفية، ونتيجته تُهمل.
            self._progress_cancel = True
            self._progress = None
            try:
                comp = self.get("progress_fill")
                instance = getattr(comp, "instance", None)
                if instance is not None:
                    instance.hide()
            except Exception as exc:  # noqa: BLE001
                log_exception("progress cancel hide", exc)
            self.last_message = "تم إلغاء الفحص"
            self.refresh()
            return self.model
        if getattr(self, "_fav_accounts_only", False):
            self._fav_accounts_only = False
            self.select_index(0)
            self.last_message = ""
            self.refresh()
            return self.model
        """EXIT من البوابات = خروج نهائي من الإضافة."""
        if getattr(self, "_shortcut_focus", None) is not None:
            self._shortcut_focus = None
            self._update_shortcut_focus()
            return self.model
        append_log("portal.exit", "final exit requested")
        return super().key_cancel()

    def key_ok(self) -> Any:
        """OK: فتح MediaScreen فوراً (حالة تحميل) لأي نوع مصدر."""
        if getattr(self, "_shortcut_focus", None) is not None:
            return self._shortcut_activate()
        try:
            source = self.current_source()
            if source is None:
                self.show_message("MultiPortalKadripro", "لا مصادر")
                self.refresh()
                return None
            try:
                from ..local_edits import save_edit
            except ImportError:
                from local_edits import save_edit  # type: ignore
            save_edit(self.data_dir, "last_account", id=str(source.id))
            try:
                from .media_screen import MediaScreen
            except ImportError:  # pragma: no cover
                from ui.media_screen import MediaScreen  # type: ignore
            kwargs: Dict[str, Any] = {
                "items": [],
                "title": getattr(source, "name", "MultiPortalKadripro") or "MultiPortalKadripro",
                "player_mode": "auto",
                "source": source,
                "provider": None,  # يُنشأ داخل خيط التحميل عبر factory
                "provider_factory": self.provider_factory,
                "storage": self.storage,
                "resume_manager": ResumeManager(self.storage) if self.storage else None,
                "executor": self.executor,
                "data_dir": self.data_dir,
            }
            if _session_can_open(getattr(self, "session", None)):
                result = _open_session(self.session, MediaScreen, **kwargs)
                self.refresh()
                return result
            screen = MediaScreen(session=None, **kwargs)
            self.last_media_screen = screen
            return screen
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_red(self) -> Any:
        """RED: تعديل (قائمة 9 نفسها؛ المفضلة على اختصار 1)."""
        return self.key_9()

    def key_4(self) -> Any:
        """4: صفحة المساعدة مباشرة."""
        try:
            try:
                from .help_screen import HelpScreen
            except ImportError:
                from help_screen import HelpScreen  # type: ignore
            if self.session is not None and hasattr(self.session, "open"):
                self.session.open(HelpScreen)
                return self.model
            return HelpScreen(session=self.session)
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_4", exc)
            return self.model

    def key_green(self, text: Optional[str] = None) -> Any:
        """GREEN: فحص صلاحية الحسابات الظاهرة (البحث بزر 8)."""
        if text is None:
            self.last_message = "جارٍ فحص الحسابات الظاهرة…"
            self.refresh()
            self.check_accounts()
            return self.model
        return self._search_prompt(text)

    def _search_prompt(self, text: Optional[str] = None) -> Any:
        """بحث بالاسم داخل المصادر (لوحة مفاتيح على الجهاز إن توفرت)."""
        try:
            if text is not None:
                self.set_search(text)
                self.show_message("بحث", "بحث عن: %s — %d نتيجة" % (
                    self.search_text or "(الكل)", len(self.visible_sources())))
                self.refresh()
                return self.model
            if _session_can_open(getattr(self, "session", None)):
                try:
                    from .keyboard_screen import KeyboardScreen as VirtualKeyBoard
                    return _open_session(
                        self.session, VirtualKeyBoard, title="بحث بالاسم",
                        text=self.search_text,
                        on_done=lambda value: None if self.is_closed
                        else self._search_prompt(value or ""))
                    return None
                except Exception as exc:  # noqa: BLE001
                    log_exception("PortalScreen VirtualKeyBoard", exc)
            # بلا لوحة مفاتيح: تبديل إلغاء البحث الحالي مع رسالة توضيحية
            if self.search_text:
                self.set_search("")
                self.show_message("بحث", "أُلغي البحث؛ كل المصادر ظاهرة")
            else:
                self.show_message("بحث", "بحث بالاسم داخل المصادر")
            self.refresh()
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def _update_selected_line(self) -> None:
        """سطر الحساب المحدد في الأعلى ملوّناً حسب الصلاحية."""
        try:
            source = self.current_source()
            if source is None:
                _set_component_text(self, "selected", "")
                return
            status = self._load_account_status().get(str(source.id)) or {}
            text = source.name
            color = "#2ECC71"
            if _source_type_name(source) in ("xtream", "stalker"):
                try:
                    from ..account_tools import expiry_label
                except ImportError:
                    from account_tools import expiry_label  # type: ignore
                if status.get("ok"):
                    text += "   —   " + expiry_label(status.get("expires_at"))
                    expires = status.get("expires_at")
                    if expires:
                        import time as _time
                        days = (expires - _time.time()) / 86400
                        color = "#E31B23" if days < 0 else "#F5C518" if days < 30 else "#2ECC71"
                    else:
                        color = "#F5C518"
                elif status:
                    text += "   —   تعذّر الفحص"
                    color = "#E31B23"
            try:
                from ..list_cache import load_list as _load_list
            except ImportError:
                from list_cache import load_list as _load_list  # type: ignore
            cached = _load_list(self.data_dir, str(source.id), "live") \
                if self.data_dir else None
            if cached:
                adult = sum(1 for c in cached[1]
                            if any(m in (c.get("name") or "").lower()
                                   for m in ("adult", "xxx", "+18", "18+", "porn", "كبار")))
                if adult:
                    text += "   —   يحتوي مجموعات كبار: %d" % adult
            _set_component_text(self, "selected", text)
            try:
                component = self["selected"]
            except Exception:
                component = None
            setter = getattr(component, "setForegroundColor", None)
            if callable(setter):
                try:
                    from enigma import gRGB  # type: ignore
                    setter(gRGB(int(color[1:], 16)))
                except Exception as color_exc:  # noqa: BLE001
                    log_exception("selected color", color_exc)
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen selected line", exc)

    def _on_selection_changed(self) -> None:
        self._update_selected_line()

    def _open_items_screen(self, title: str, items: list) -> Any:
        try:
            from .media_screen import MediaScreen
        except ImportError:  # pragma: no cover
            from ui.media_screen import MediaScreen  # type: ignore
        if _session_can_open(getattr(self, "session", None)):
            return _open_session(self.session, MediaScreen, items=items,
                                 title=title, storage=self.storage,
                                 data_dir=self.data_dir)
        return MediaScreen(session=None, items=items, title=title,
                           storage=self.storage, data_dir=self.data_dir)

    def key_1(self) -> Any:
        """1: تفضيل الحساب المحدد (إضافة/إزالة من المفضلة)."""
        source = self.current_source()
        if source is None:
            self.last_message = "لا مصادر"
            self.refresh()
            return self.model
        added = self.toggle_portal_favorite(source)
        self.last_message = "%s: %s" % (
            "أُضيف إلى المفضلة" if added else "أُزيل من المفضلة",
            source.name)
        self.refresh()
        return added

    def key_5(self) -> Any:
        """5: معلومات الحساب."""
        return self.key_info()

    def key_6(self, confirmed: bool = False) -> Any:
        """6: مسح السجل فقط (لا يمس المفضلة)."""
        if not confirmed and _session_can_open(getattr(self, "session", None)):
            try:
                from Screens.ChoiceBox import ChoiceBox  # type: ignore
                self.session.openWithCallback(
                    lambda a: self.key_6(confirmed=True)
                    if a and a[1] == "yes" else None,
                    ChoiceBox, title="مسح سجل المشاهدة؟",
                    list=[("نعم، امسح السجل", "yes"), ("إلغاء", "no")])
                return self.model
            except Exception as exc:  # noqa: BLE001
                log_exception("clear recent confirm", exc)
        try:
            path = os.path.join(self.data_dir, "recent.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[]")
        except Exception as exc:  # noqa: BLE001
            log_exception("clear recent", exc)
        self.last_message = "مُسح السجل"
        self.refresh()
        return self.model

    def key_7(self, section: str = "") -> Any:
        """7: اختيار قسم المفضلة: حسابات كاملة أو قنوات مختارة."""
        if not section and _session_can_open(getattr(self, "session", None)):
            try:
                from Screens.ChoiceBox import ChoiceBox  # type: ignore
                self.session.openWithCallback(
                    lambda a: self.key_7(a[1]) if a else None,
                    ChoiceBox, title="المفضلة",
                    list=[("حسابات مفضلة", "accounts"),
                          ("قنوات مفضلة", "channels")])
                return self.model
            except Exception as exc:  # noqa: BLE001
                log_exception("favorites choice", exc)
        if section == "accounts":
            self._fav_accounts_only = True
            self.search_text = ""
            self.select_index(0)
            self.last_message = "الحسابات المفضلة — EXIT للرجوع لكل الحسابات"
            self.refresh()
            return self.model
        self._fav_accounts_only = False
        return self._favorite_channels()

    def _favorite_channels(self) -> Any:
        """القنوات المفضلة فقط، مع اسم حساب كل قناة."""
        try:
            from ..providers.media import MediaItem, MediaKind
        except ImportError:
            from providers.media import MediaItem, MediaKind  # type: ignore
        favorites = self.storage.list_favorites() if self.storage else []
        items = [MediaItem(id=str(f.id or f.name), name=f.name,
                           kind=MediaKind.LIVE, stream_url=f.url,
                           group=f.source_name)
                 for f in favorites if f.kind != "portal"]
        if not items:
            self.last_message = "لا قنوات مفضلة بعد — اضغط 1 على قناة لإضافتها"
            self.refresh()
            return self.model
        return self._open_items_screen("القنوات المفضلة", items)

    def key_2(self) -> Any:
        """2: آخر ما شاهدت."""
        try:
            from ..providers.media import MediaItem, MediaKind
        except ImportError:
            from providers.media import MediaItem, MediaKind  # type: ignore
        recent = []
        if self.data_dir:
            try:
                import json as _json
                with open(os.path.join(self.data_dir, "recent.json"),
                          encoding="utf-8") as fh:
                    recent = _json.load(fh)
            except Exception:
                recent = []
        items = [MediaItem(id=str(r.get("id") or r.get("name")),
                           name=r.get("name") or "",
                           kind=MediaKind.from_value(r.get("kind") or "live"),
                           stream_url=r.get("stream_url"),
                           logo=r.get("logo"), group=r.get("group"))
                 for r in recent]
        if not items:
            self.last_message = "لا مشاهدات سابقة بعد"
            self.refresh()
            return self.model
        return self._open_items_screen("آخر ما شاهدت", items)

    def key_3(self) -> Any:
        """3: تدوير ترتيب الحسابات اسم/نوع/صلاحية."""
        order = ["name", "type", "expiry"]
        current = getattr(self, "_sort_mode", "name")
        mode = order[(order.index(current) + 1) % len(order)] \
            if current in order else "name"
        self._sort_mode = mode
        status = self._load_account_status()
        if mode == "name":
            self.source_list.sort(key=lambda s: (s.name or "").lower())
        elif mode == "type":
            self.source_list.sort(
                key=lambda s: (_source_type_name(s), (s.name or "").lower()))
        else:
            self.source_list.sort(
                key=lambda s: -((status.get(str(s.id)) or {}).get(
                    "expires_at") or 0))
        self.reset_selection()
        self.last_message = "الترتيب: %s" % {
            "name": "الاسم", "type": "النوع", "expiry": "الصلاحية"}[mode]
        self.refresh()
        return self.model

    def key_8(self) -> Any:
        """8: بحث بالاسم داخل الحسابات."""
        return self._search_prompt()

    def key_0(self) -> Any:
        """0: إعادة قراءة الحسابات وفحص الظاهر منها."""
        self.import_sources(show_message=False, check=True)
        return self.model

    def key_9(self) -> Any:
        """9/ضغط مطوّل: قائمة إجراءات الحساب المحدد."""
        source = self.current_source()
        if source is None:
            return self.model
        try:
            from .context_menu import ContextMenuScreen
        except ImportError:  # pragma: no cover
            from ui.context_menu import ContextMenuScreen  # type: ignore
        actions = [("open", "فتح"), ("rename", "إعادة تسمية"),
                   ("favorite", "مفضلة"), ("info", "معلومات الحساب"),
                   ("check", "فحص الصلاحية الآن"),
                   ("delete", "حذف من القائمة"),
                   ("delete_invalid", "حذف الحسابات غير الصالحة"),
                   ("delete_all", "حذف كل الحسابات (عدا المفضلة)"),
                   ("delete_favorites", "حذف المفضلة كلها")]
        if _session_can_open(getattr(self, "session", None)):
            return _open_session(self.session, ContextMenuScreen,
                                 title=source.name, actions=actions, data_dir=self.data_dir,
                                 on_choice=lambda c: self._context_action(source, c))
        return ContextMenuScreen(session=None, title=source.name,
                                 actions=actions,
                                 on_choice=lambda c: self._context_action(source, c))

    def _context_action(self, source: Any, choice: str) -> Any:
        try:
            from ..local_edits import save_edit
        except ImportError:
            from local_edits import save_edit  # type: ignore
        if choice == "open":
            return self.key_ok()
        if choice == "favorite":
            return self.key_1()
        if choice == "info":
            return self.key_info()
        if choice == "check":
            self.check_accounts()
            return self.model
        if choice == "delete":
            save_edit(self.data_dir, "source|%s" % source.id, hidden=True)
            self.last_message = "حُذف %s من القائمة (محلياً)" % source.name
            self.reset_selection()
            self.refresh()
            return self.model
        if choice == "delete_invalid":
            return self._delete_invalid_accounts()
        if choice == "delete_favorites":
            if self.storage:
                self.storage.clear_favorites()
            self.last_message = "حُذفت المفضلة كلها"
            self.refresh()
            return self.model
        if choice == "delete_all":
            # الحسابات فقط، والمفضلة محمية لا تُحذف إلا بأمر خاص.
            fav_ids = {str(f.source_id) for f in
                       (self.storage.list_favorites() if self.storage else [])}
            targets = [src for src in self.visible_sources(ignore_search=True)
                       if _source_type_name(src) in ("xtream", "stalker")
                       and str(src.id) not in fav_ids]
            count = self._set_sources_hidden(targets, True)
            self.last_message = "حُذف %d حساباً من القائمة" % count
            self.reset_selection()
            self.refresh()
            return self.model
        if choice == "rename":
            return self._rename_source(source)
        return self.model

    def _rename_source(self, source: Any) -> Any:
        def done(name: Any) -> None:
            if name:
                try:
                    from ..local_edits import save_edit
                except ImportError:
                    from local_edits import save_edit  # type: ignore
                save_edit(self.data_dir, "source|%s" % source.id,
                          name=str(name))
                source.name = str(name)
            self.refresh()
        try:
            from .keyboard_screen import KeyboardScreen as VirtualKeyBoard
            if _session_can_open(getattr(self, "session", None)):
                return _open_session(self.session, VirtualKeyBoard,
                                     title="إعادة تسمية", text=source.name,
                                     on_done=done)
        except Exception as exc:  # noqa: BLE001
            log_exception("VirtualKeyBoard rename", exc)
        self.last_message = "لوحة المفاتيح غير متاحة على هذه الصورة"
        self.refresh()
        return self.model

    def key_yellow(self) -> Any:
        """YELLOW: اختيار استيراد M3U أو حسابات بالتصفح، أو إعادة الاستيراد."""
        try:
            if _session_can_open(getattr(self, "session", None)):
                from Screens.ChoiceBox import ChoiceBox
                self.session.openWithCallback(
                    self._import_choice, ChoiceBox,
                    title="استيراد",
                    list=[("ملف M3U من الجهاز", "m3u"),
                          ("حسابات Xtream/Stalker من ملف", "accounts"),
                          ("إعادة استيراد مجلد التطبيق", "reload")])
                return None
            return self.import_sources()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None


    def _import_start_dir(self, kind: str) -> str:
        try:
            from ..local_edits import load_edits
        except ImportError:
            from local_edits import load_edits  # type: ignore
        last = (load_edits(self.data_dir).get("import") or {}).get("last_dir")
        candidates = [last]
        if kind == "m3u":
            candidates.append("/media/hdd/playlist")
        candidates.extend(["/media/hdd", "/media", "/"])
        for candidate in candidates:
            if candidate and os.path.isdir(candidate):
                return candidate
        return "/"

    def _import_choice(self, choice):
        if not choice:
            return
        kind = choice[1]
        if kind == "reload":
            self.import_sources()
            return
        try:
            from .file_browser import FileBrowserScreen
        except ImportError:
            from ui.file_browser import FileBrowserScreen  # type: ignore
        _open_session(self.session, FileBrowserScreen,
                      start=self._import_start_dir(kind),
                      on_pick=lambda path: self._import_file(path, kind),
                      title="اختيار ملف")

    def _sources_from_file(self, path: str) -> List[Source]:
        found = list(load_sources(path))
        try:
            try:
                from ..account_tools import smart_extract
            except ImportError:
                from account_tools import smart_extract  # type: ignore
            with open(path, encoding="utf-8", errors="ignore") as fh:
                smart, report = smart_extract(fh.read())
            self._last_smart_report = report
            found.extend(smart)
        except Exception as exc:  # noqa: BLE001
            log_exception("import smart_extract", exc)
        return _deduplicate(found)

    def _migrate_legacy_imported_m3u(self, new_basename: str) -> None:
        """نقل الاستيراد القديم الواحد إلى sources/ حتى لا يضيع أو يتكرر."""
        import shutil
        legacy_meta = os.path.join(self.data_dir, "imported_source.txt")
        legacy_file = os.path.join(self.data_dir, "imported.m3u")
        if not (os.path.isfile(legacy_meta) and os.path.isfile(legacy_file)):
            return
        try:
            legacy_sources = load_sources(legacy_meta)
            legacy_name = (legacy_sources[0].name if legacy_sources
                           else "imported.m3u")
            legacy_base = os.path.basename(str(legacy_name).replace("\\", "/"))
            if legacy_base and legacy_base != new_basename:
                if not legacy_base.lower().endswith((".m3u", ".m3u8")):
                    legacy_base += ".m3u"
                sources_dir = os.path.join(self.data_dir, "sources")
                os.makedirs(sources_dir, exist_ok=True)
                target = os.path.join(sources_dir, legacy_base)
                if not os.path.exists(target):
                    shutil.copyfile(legacy_file, target)
            os.remove(legacy_meta)
            os.remove(legacy_file)
        except Exception as exc:  # noqa: BLE001
            log_exception("migrate legacy imported m3u", exc)

    def _import_file(self, path, kind):
        import shutil
        try:
            if not self.data_dir:
                raise ValueError("لا مجلد بيانات للاستيراد")
            try:
                from ..local_edits import save_edit
            except ImportError:
                from local_edits import save_edit  # type: ignore
            save_edit(self.data_dir, "import",
                      last_dir=os.path.dirname(os.path.abspath(path)))
            if kind == "m3u":
                if not str(path).lower().endswith((".m3u", ".m3u8")):
                    self.last_message = "اختر ملف M3U أو M3U8 لاستيراد القائمة"
                    self.refresh()
                    return self.model
                try:
                    from ..m3u_parser import parse_m3u_file
                except ImportError:
                    from m3u_parser import parse_m3u_file  # type: ignore
                playlist = parse_m3u_file(path)
                entries = getattr(playlist, "entries", []) or []
                if not entries:
                    self.last_message = ("لم يُستورد %s: لا قنوات صالحة في الملف"
                                         % os.path.basename(path))
                    self.refresh()
                    return self.model
                basename = os.path.basename(str(path).replace("\\", "/"))
                self._migrate_legacy_imported_m3u(basename)
                sources_dir = os.path.join(self.data_dir, "sources")
                os.makedirs(sources_dir, exist_ok=True)
                target = os.path.join(sources_dir, basename)
                if os.path.abspath(path) != os.path.abspath(target):
                    shutil.copyfile(path, target)
                imported = load_sources(target)
                self.import_sources(show_message=False, check=False)
                self._set_sources_hidden(imported, False)
                if imported:
                    self._select_source(imported[0].id)
                self.last_message = ("استُوردت القائمة %s (%d قناة) — "
                                     "اضغط OK لفتحها"
                                     % (basename, len(entries)))
                self.refresh()
                return self.model

            imported = [src for src in self._sources_from_file(path)
                        if _source_type_name(src) in ("xtream", "stalker")]
            if not imported:
                self.last_message = ("لم يُستورد %s: لا حسابات Xtream/Stalker "
                                     "صالحة في الملف، وبقيت حساباتك كما هي"
                                     % os.path.basename(path))
                self.refresh()
                return self.model
            # الاستيراد يُضيف ولا يمسح: كل ملف يُحفظ مستقلاً ببصمة محتواه،
            # والحسابات السابقة تبقى. استيراد الملف نفسه ثانية لا يضاعف.
            existing_ids = {str(src.id) for src in self.source_list}
            was_visible_ids = {str(src.id) for src in
                               self.visible_sources(ignore_search=True)}
            import hashlib
            with open(path, "rb") as fh:
                digest = hashlib.sha1(fh.read()).hexdigest()[:12]
            sources_dir = os.path.join(self.data_dir, "sources")
            os.makedirs(sources_dir, exist_ok=True)
            target = os.path.join(sources_dir,
                                  "accounts_%s.txt" % digest)
            if os.path.abspath(path) != os.path.abspath(target) \
                    and not os.path.exists(target):
                shutil.copyfile(path, target)
                try:
                    os.chmod(target, 0o600)
                except OSError as chmod_exc:
                    log_exception("import accounts chmod", chmod_exc)
            self.import_sources(show_message=False, check=False)
            # الاستيراد الصريح يُظهر الحسابات المستوردة حتى لو حُذفت سابقاً.
            self._set_sources_hidden(imported, False)
            visible = self.visible_sources(ignore_search=True)
            visible_ids = {str(src.id) for src in visible}
            imported_visible = [src for src in imported
                                if str(src.id) in visible_ids]
            if imported_visible:
                self._select_source(imported_visible[0].id)
            # تاريخ مكتوب بجانب MAC يظهر فوراً قبل فحص الخادم.
            status = self._load_account_status()
            seeded = False
            for src in imported_visible:
                hint = (getattr(src, "extra", None) or {}).get(
                    "expiry_hint")
                if hint and not (status.get(str(src.id)) or {}).get(
                        "expires_at"):
                    status[str(src.id)] = {"ok": True,
                                           "expires_at": int(hint),
                                           "error": None, "hint": True}
                    seeded = True
            if seeded:
                self._save_account_status(status)
            new_count = len([s for s in imported
                             if str(s.id) not in existing_ids])
            already_count = len(imported) - new_count
            stalker_count = len([s for s in imported
                                 if _source_type_name(s) == "stalker"])
            incomplete = int((getattr(self, "_last_smart_report", None)
                              or {}).get("incomplete") or 0)
            self.last_message = (
                "أُضيف %d حساباً جديداً من %s (Stalker: %d)، "
                "و%d كان موجوداً، والمجموع الآن %d"
                % (new_count, os.path.basename(path), stalker_count,
                   already_count, len(visible)))
            if incomplete:
                self.last_message += " — تُرك %d ناقصاً بلا هوست أو MAC" % incomplete
            self.refresh()
            # فحص الجديد فقط (أو العائد من الحذف)، لا كل الحسابات.
            to_check = [src for src in imported_visible
                        if str(src.id) not in was_visible_ids]
            self.check_accounts(targets=to_check)
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("import file", exc)
            self.last_message = "فشل استيراد %s" % os.path.basename(str(path))
            self.refresh()
            return self.model

    def key_blue(self) -> Any:
        """BLUE: شاشة الترجمة وحالة مفتاح SubDL."""
        try:
            try:
                from .subtitles_screen import SubtitlesScreen
            except ImportError:  # pragma: no cover
                from ui.subtitles_screen import SubtitlesScreen  # type: ignore
            if _session_can_open(getattr(self, "session", None)):
                return _open_session(self.session, SubtitlesScreen,
                                     data_dir=self.data_dir, storage=self.storage)
            return SubtitlesScreen(session=None, data_dir=self.data_dir, storage=self.storage)
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if _session_can_open(getattr(self, "session", None)):
                try:
                    from .settings_screen import SettingsScreen
                except ImportError:  # pragma: no cover
                    from ui.settings_screen import SettingsScreen  # type: ignore
                return _open_session(self.session, SettingsScreen, data_dir=self.data_dir)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        """INFO: هوست وماك وصلاحية الحساب على شاشة المستخدم نفسه."""
        try:
            source = self.current_source()
            if source is None:
                text = "لا مصادر"
            else:
                status = self._load_account_status().get(str(source.id), {})
                lines = [source.name,
                         "النوع: %s" % _source_type_name(source),
                         "الهوست: %s" % (source.url or "-")]
                if getattr(source, "mac", None):
                    lines.append("MAC: %s" % source.mac)
                if getattr(source, "username", None):
                    lines.append("المستخدم: %s" % source.username)
                expiry = status.get("expires_at") or (
                    getattr(source, "extra", {}) or {}).get("expiry_hint")
                if isinstance(expiry, (int, float)) or (
                        isinstance(expiry, str) and expiry.isdigit()
                        and len(expiry) >= 10):
                    import datetime as _dt
                    expiry = _dt.datetime.fromtimestamp(
                        int(str(expiry)[:10])).strftime("%Y-%m-%d")
                lines.append("الصلاحية: %s" % (expiry or "غير معروفة"))
                lines.append("آخر فحص: %s" % (
                    "ناجح" if status.get("ok") else
                    (status.get("error") or "لم يُفحص")))
                text = "\n".join(lines)
            self.last_info = text
            self.show_message("تفاصيل المصدر", text)
            self.refresh()
            return text
        except Exception as exc:  # noqa: BLE001
            log_exception("PortalScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
            return None


def _session_can_open(session: Any) -> bool:
    return session is not None and callable(getattr(session, "open", None))


def _open_session(session: Any, screen_cls: Any, *args: Any, **kwargs: Any) -> Any:
    if not _session_can_open(session):
        return None
    try:
        return session.open(screen_cls, *args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log_exception("_open_session:%s" % getattr(screen_cls, "__name__", screen_cls), exc,
                      show_message=True, session=session)
        return None


def _source_type_name(source: Source) -> str:
    value = getattr(getattr(source, "type", None), "value", None)
    return str(value or getattr(source, "type", "") or "").lower()


def _deduplicate(sources: List[Source]) -> List[Source]:
    try:
        try:
            from ..config_loader import deduplicate_sources
        except ImportError:  # pragma: no cover
            from config_loader import deduplicate_sources  # type: ignore
        return list(deduplicate_sources(sources))
    except Exception as exc:  # noqa: BLE001
        log_exception("PortalScreen deduplicate", exc)
        return list(sources)


def _merge_builtin_sources(sources: List[Source]) -> List[Source]:
    """مصادر محفوظة + مصدر M3U عربي مدمج، دون تكرار."""
    out = list(sources or [])
    try:
        builtin = arabic_m3u_source()
        builtin_id = getattr(builtin, "id", "builtin-arabic-m3u")
        builtin_url = getattr(builtin, "url", ARABIC_M3U_URL)
        for source in out:
            if getattr(source, "id", "") == builtin_id:
                return out
            if getattr(source, "url", "") == builtin_url:
                return out
            if getattr(source, "url", "") == ARABIC_M3U_URL:
                return out
        out.append(builtin)
    except Exception as exc:  # noqa: BLE001
        log_exception("_merge_builtin_sources", exc)
    return out


def _source_row(s: Source, is_favorite: bool = False, status: Any = None) -> Dict[str, Any]:
    type_label = {"stalker": "Stalker", "xtream": "Xtream", "m3u": "M3U"}.get(
        _source_type_name(s), "Unknown")
    # القائمة تعرض تسمية المضيف الآمنة فقط — لا مسار/استعلام/أسرار
    expiry = ""
    if isinstance(status, dict) and _source_type_name(s) in ("xtream", "stalker"):
        try:
            from ..account_tools import expiry_label
        except ImportError:
            from account_tools import expiry_label  # type: ignore
        expiry = expiry_label(status.get("expires_at")) if status.get("ok") \
            else "تعذّر الفحص"
    return {"name": s.name, "type": type_label, "url": safe_url_label(s.url),
            "enabled": s.enabled, "id": s.id, "is_favorite": bool(is_favorite),
            "expiry": expiry}


__all__ = ["PortalScreen", "DATA_DIR_SOURCE_FILES"]
