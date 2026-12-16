# -*- coding: utf-8 -*-
"""
شاشة القنوات/الأفلام/المسلسلات (ui.media_screen) — FHD.

موصولة بالمزوّدين: تبويبات Live/Movies/Series تُحمَّل كسولاً في خيط منفصل
(لا على خيط الواجهة)، فلتر تصنيف دوّار، حلقات مسلسل، حلّ رابط التشغيل عبر
المزوّد (Stalker create_link/resolve_stream_url)، استئناف، مفضلة، ترجمة.
حالة التحميل/الخطأ ظاهرة في النموذج (`model["loading"]`/`model["error"]`)
والخطأ منقّح دائماً. آمن بلا `enigma`.

للحقن في الاختبارات: `provider` جاهز أو `provider_factory(source)`،
و`executor` (دالة تنفّذ job؛ متزامنة مثل `lambda fn: fn()`) أو
`join_background()` لانتظار الخيط الافتراضي.
"""
from __future__ import annotations

import inspect
import re
from typing import Any, Callable, Dict, List, Optional, Union

try:
    from ..models import Favorite, FavoriteKind
    from ..providers.media import MediaItem, MediaKind
    from ..player.resume import ResumeManager, key_for_media_item
    from ..player.stream_url import PlayerMode, from_media_item, resolve_player_url
    from ..redact import redact_text, redact_url, safe_url_label
    from .base_screen import (SafeScreen, _deliver_after, _set_component_text,
                              note_playback_started, note_playback_stopped,
                              stop_unmanaged_playback)
    from .crash_logger import append_log, log_exception
except ImportError:  # pragma: no cover
    from models import Favorite, FavoriteKind  # type: ignore
    from providers.media import MediaItem, MediaKind  # type: ignore
    from player.resume import ResumeManager, key_for_media_item  # type: ignore
    from player.stream_url import PlayerMode, from_media_item, resolve_player_url  # type: ignore
    from redact import redact_text, redact_url, safe_url_label  # type: ignore
    from ui.base_screen import (SafeScreen, _deliver_after, _set_component_text,  # type: ignore
                                note_playback_started, note_playback_stopped,
                                stop_unmanaged_playback)
    from ui.crash_logger import append_log, log_exception  # type: ignore

SKIN_NAME = "media_fhd.xml"

_TAB_LIVE = "live"
_TAB_MOVIES = "movies"
_TAB_SERIES = "series"
_TABS = [_TAB_LIVE, _TAB_MOVIES, _TAB_SERIES]
_TAB_LABELS = {_TAB_LIVE: "مباشر", _TAB_MOVIES: "أفلام", _TAB_SERIES: "مسلسلات"}
# واجهة المزوّد الموحّدة لكل تبويب: (دالة التصنيفات، دالة العناصر)
_PROVIDER_METHODS = {
    _TAB_LIVE: ("live_categories", "live_streams"),
    _TAB_MOVIES: ("vod_categories", "vod_streams"),
    _TAB_SERIES: ("series_categories", "series"),
}
_TAB_KINDS = {
    _TAB_LIVE: (MediaKind.LIVE, MediaKind.RADIO, MediaKind.UNKNOWN),
    _TAB_MOVIES: (MediaKind.MOVIE,),
    _TAB_SERIES: (MediaKind.SERIES,),
}
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s'\"]+")


class _LazyRows:
    """تسلسل صفوف كسول: الطول والفهرسة دون بناء كل القواميس."""

    def __init__(self, items, make_row):
        self._items = items
        self._make_row = make_row

    def __len__(self):
        return len(self._items)

    def __bool__(self):
        return bool(self._items)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self._make_row(i) for i in self._items[index]]
        return self._make_row(self._items[index])

    def __iter__(self):
        for i in self._items:
            yield self._make_row(i)



def _default_provider_factory(source: Any, data_dir: Any = None) -> Any:
    try:
        from ..providers import create_provider
    except ImportError:  # pragma: no cover
        from providers import create_provider  # type: ignore
    return create_provider(source, data_dir=data_dir)


def _source_type_name(source: Any) -> str:
    value = getattr(getattr(source, "type", None), "value", None)
    return str(value or getattr(source, "type", "") or "").lower()


def _clean_channel_name(name: str) -> str:
    """تنظيف أسماء مشوّشة ببيانات tvg خام من المزوّد."""
    text = str(name or "")
    text = re.sub(r'tvg-[a-z-]+="[^"]*"', "", text)
    text = re.sub(r'\s{2,}', " ", text).strip(" ,")
    return text or str(name or "")


class MediaScreen(SafeScreen):
    """شاشة محتوى موصولة بمزوّد (Xtream/Stalker) أو قائمة M3U محلية."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, *, items: Optional[List[MediaItem]] = None,
                 resume_manager: Optional[ResumeManager] = None, title: str = "MultiPortalKadripro",
                 player_mode: Union[str, PlayerMode] = PlayerMode.AUTO,
                 source: Any = None, provider: Any = None,
                 provider_factory: Optional[Callable[..., Any]] = None,
                 storage: Any = None, executor: Any = None,
                 m3u_loader: Optional[Callable[[Any], List[MediaItem]]] = None,
                 data_dir: Optional[str] = None, **kwargs: Any) -> None:
        super().__init__(session, title=title, **kwargs)
        self.media_source = source
        self.provider = provider
        self.provider_factory = provider_factory
        self.storage = storage
        self.executor = executor
        self.m3u_loader = m3u_loader
        self.data_dir = data_dir or getattr(storage, "storage_dir", None)
        if resume_manager is None and storage is not None:
            resume_manager = ResumeManager(storage)
        self.resume_manager = resume_manager
        if self.storage is None and resume_manager is not None:
            self.storage = getattr(resume_manager, "storage", None)
        self.player_mode = PlayerMode.from_value(player_mode)
        try:
            from ..app_settings import load_settings as _ls3
        except ImportError:
            from app_settings import load_settings as _ls3  # type: ignore
        _chosen = _ls3(self.data_dir).get("player", "auto") if self.data_dir else "auto"
        if _chosen and _chosen != "auto":
            self.player_mode = PlayerMode.from_value(_chosen)
        self.active_tab = _TAB_LIVE
        self.filter_text = ""
        self.sort_by = "name"
        # حالة ظاهرة في النموذج
        self.loading = False
        self.error: Optional[str] = None
        self.status = ""
        self.last_playback: Any = None
        self.last_info = ""
        self.pending_seek_seconds = 0.0
        # حالة المشغّل: منع OK المتكرر، واستعادة الخدمة السابقة عند الإغلاق
        self._playback_pending = False
        self._player_active = False
        self._fallback_playing = False
        self._previous_service_ref: Any = None
        self._playing_item: Optional[MediaItem] = None
        self._playlist_snapshot: List[MediaItem] = []
        self._playlist_index = 0
        self._seek_timer: Any = None
        # Cache القائمة الكبيرة: لا إعادة فرز/بناء صفوف عند كل refresh
        self._items_version = 0
        self._visible_cache_key: Any = None
        self._visible_cache: List[MediaItem] = []
        self._rows_cache_key: Any = None
        self._rows_cache: List[Dict[str, Any]] = []
        self._categories_cache: Dict[Any, List[Any]] = {}
        # بيانات التبويبات/التصنيفات
        self.all_items: List[MediaItem] = list(items or [])
        self._tab_items: Dict[str, List[MediaItem]] = {}
        self._tab_categories: Dict[str, List[Any]] = {}
        self._category_index: Dict[str, int] = {tab: 0 for tab in _TABS}
        self._loaded_tabs: set = set()
        self._authenticated = False  # المصادقة عند أول تحميل، حتى مع مزوّد جاهز
        self._load_seq = 0
        # وضع الحلقات
        self._episodes: Optional[List[MediaItem]] = None
        self._episodes_series: Optional[MediaItem] = None
        self.set_title(title)
        try:
            from Components.VideoWindow import VideoWindow
            self["VideoPicture"] = VideoWindow(decoder=0)
        except Exception as vw_exc:  # noqa: BLE001
            log_exception("VideoWindow", vw_exc)
        if self._needs_remote_load():
            self.loading = True
            self.status = "جارٍ التحميل…"
            self.refresh()
            self.load_tab(self.active_tab)
        else:
            self.refresh()

    # ------------------------------------------------------------------
    # وضع المصدر
    # ------------------------------------------------------------------
    def _is_m3u(self) -> bool:
        return self.provider is None and self.provider_factory is None \
            and _source_type_name(self.media_source) == "m3u"

    def _needs_remote_load(self) -> bool:
        if self.provider is not None or self.provider_factory is not None:
            return True
        if self.media_source is None:
            return False
        # مصدر بلا عناصر جاهزة: M3U يُجلب محلياً/شبكياً، وغيره عبر مزوّد
        return not self.all_items

    def _ensure_provider(self) -> Any:
        """إنشاء المزوّد + مصادقة صارمة (يُستدعى في خيط الخلفية فقط)."""
        if self.provider is None:
            if self.provider_factory is not None:
                self.provider = _call_factory(self.provider_factory,
                                              self.media_source)
            else:
                self.provider = _default_provider_factory(
                    self.media_source, data_dir=self.data_dir)
        if self.provider is None:
            raise ValueError("لا مزوّد لهذا المصدر")
        if not self._authenticated:
            authenticate = getattr(self.provider, "authenticate", None)
            if callable(authenticate):
                result = authenticate()
                if result is False:
                    raise ValueError("فشلت المصادقة مع المصدر")
            self._authenticated = True
        return self.provider

    # ------------------------------------------------------------------
    # تحميل التبويبات (كسول، في الخلفية)
    # ------------------------------------------------------------------
    def load_tab(self, tab: str, *, force: bool = False) -> None:
        """تحميل تبويب من المزوّد/M3U في الخلفية إن لم يكن محمّلاً."""
        if self.is_closed:
            return
        if tab not in _TABS:
            tab = _TAB_LIVE
        if not force and tab in self._loaded_tabs and not self._is_m3u():
            self.refresh()
            return
        if not force and self._cache_available(tab):
            self._load_cache_async(tab)
            return
        self._load_seq += 1
        seq = self._load_seq
        category = self.current_category(tab)
        category_id = getattr(category, "id", None) if category is not None else None
        self.loading = True
        self.error = None
        self.status = "جارٍ تحميل %s…" % _TAB_LABELS[tab]
        self.refresh()

        def work() -> Dict[str, Any]:
            if self._is_m3u():
                return {"items": self._load_m3u_items(), "categories": []}
            provider = self._ensure_provider()
            cat_method, items_method = _PROVIDER_METHODS[tab]
            categories: List[Any] = []
            fetch_categories = getattr(provider, cat_method, None)
            if callable(fetch_categories):
                categories = list(fetch_categories() or [])
                if categories:
                    # المجموعات أولاً: تظهر فور جلبها بينما تُجلب
                    # القنوات، دون تغيير طريقة الجلب أو الكاش.
                    def _show_groups(cats=list(categories)):
                        if seq != getattr(self, "_load_seq", -1) \
                                or self.is_closed:
                            return
                        if not self._is_m3u():
                            self._tab_categories[tab] = cats
                        self.status = "جُلبت %d مجموعة، جارٍ جلب القنوات…" \
                            % len(cats)
                        self._invalidate_items_cache()
                        self.refresh()
                    self.enqueue_ui(_show_groups)
            fetch_items = getattr(provider, items_method, None)
            if not callable(fetch_items):
                raise ValueError("المزوّد لا يدعم تبويب %s" % _TAB_LABELS[tab])
            items = list(fetch_items(category_id) or [])
            for item in items:
                self._stamp_item(item)
            return {"items": items, "categories": categories}

        def on_done(result: Any, exc: Optional[BaseException]) -> None:
            if seq != getattr(self, "_load_seq", -1) or self.is_closed:
                return  # نتيجة قديمة أو شاشة مغلقة — تُهمل تماماً
            self.loading = False
            if exc is not None:
                self.error = redact_text(str(exc)) or exc.__class__.__name__
                self.status = "خطأ في التحميل"
                log_exception("MediaScreen.load_tab:%s" % tab, exc if isinstance(exc, Exception) else None)
            else:
                self.error = None
                self.status = "جُلبت %d قناة في %d مجموعة" % (
                    len(result["items"]), len(result["categories"]))
                if self._is_m3u():
                    self.all_items = list(result["items"])
                    for loaded in _TABS:
                        self._loaded_tabs.add(loaded)
                else:
                    self._tab_items[tab] = list(result["items"])
                    if result["categories"] or tab not in self._tab_categories:
                        self._tab_categories[tab] = list(result["categories"])
                    self._loaded_tabs.add(tab)
            if exc is None:
                self._save_to_cache(tab, result["items"], result["categories"])
            self._invalidate_items_cache()
            self.refresh()

        self.run_background(work, on_done, executor=self.executor)

    def _cache_key(self) -> str:
        src = self.media_source
        base = str(getattr(src, "id", None) or getattr(src, "url", None)
                   or self.title_text)
        ident = str(getattr(src, "username", None)
                    or getattr(src, "mac", None) or "")
        return base + "|" + ident if ident else base

    def _cache_keys(self):
        src = self.media_source
        keys = [self._cache_key()]
        legacy = str(getattr(src, "id", None) or getattr(src, "url", None)
                     or self.title_text)
        if legacy not in keys:
            keys.append(legacy)
        return keys

    def _cache_available(self, tab: str) -> bool:
        if not self.data_dir or self.media_source is None:
            return False
        try:
            try:
                from ..list_cache import cache_exists
            except ImportError:
                from list_cache import cache_exists  # type: ignore
            return any(cache_exists(self.data_dir, k, tab)
                       for k in self._cache_keys())
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen cache exists", exc)
            return False

    def _load_cache_async(self, tab: str) -> None:
        """قراءة الكاش وبناء العناصر في الخلفية حتى لا تتجمد الواجهة."""
        self._load_seq += 1
        seq = self._load_seq
        self.loading = True
        self.error = None
        self.status = "جارٍ قراءة القائمة من ذاكرة الجهاز…"
        self.refresh()
        import time as _time
        started = _time.monotonic()

        def work():
            try:
                from ..list_cache import cache_is_current
            except ImportError:
                from list_cache import cache_is_current  # type: ignore
            for key in self._cache_keys():
                got = self._read_cache(tab, key)
                if got is not None:
                    upgrade = key != self._cache_key() or not cache_is_current(
                        self.data_dir, key, tab)
                    return got + (upgrade,)
            return None

        def on_done(result, exc):
            if seq != getattr(self, "_load_seq", -1) or self.is_closed:
                return
            if exc is not None or result is None:
                append_log("cache", "miss tab=%s" % tab)
                self.loading = False
                self.load_tab(tab, force=True)
                return
            items, cats, saved_at, upgrade = result
            self.loading = False
            self.error = None
            if self._is_m3u():
                self.all_items = items
                for loaded in _TABS:
                    self._loaded_tabs.add(loaded)
            else:
                self._tab_items[tab] = items
                self._tab_categories[tab] = cats
                self._loaded_tabs.add(tab)
            append_log("cache", "hit tab=%s items=%d cats=%d read_s=%.2f" % (
                tab, len(items), len(cats), _time.monotonic() - started))
            self.status = "من ذاكرة الجهاز: %d عنصراً — آخر تحديث %s — اضغط 0 للتحديث" % (
                len(items),
                _time.strftime("%d-%m-%Y %H:%M", _time.localtime(saved_at)))
            self._invalidate_items_cache()
            self.refresh()
            # ترقية الصيغة القديمة الثقيلة إلى الخفيفة في الخلفية
            if upgrade:
                self._save_to_cache(tab, items, cats)

        self.run_background(work, on_done, executor=self.executor)

    def _read_cache(self, tab: str, key: str):
        """(items, cats, saved_at) أو None — يُستدعى في خيط خلفية."""
        try:
            try:
                from ..list_cache import load_list
            except ImportError:
                from list_cache import load_list  # type: ignore
            cached = load_list(self.data_dir, key, tab)
            if not cached:
                return None
            raw_items, raw_categories, saved_at = cached
            if not raw_items:
                return None
            src_url = str(getattr(self.media_source, "url", "") or "")
            if src_url.startswith(("file://", "/")):
                import os as _os
                local_path = src_url[7:] if src_url.startswith("file://") else src_url
                try:
                    if _os.path.getmtime(local_path) > saved_at:
                        return None
                except OSError as exc:
                    log_exception("MediaScreen cache mtime", exc)
            fields = MediaItem.__dataclass_fields__
            defaults = {f: None for f in fields}
            defaults.update(kind=MediaKind.UNKNOWN, headers={}, extra={})
            items = []
            for raw in raw_items:
                item = object.__new__(MediaItem)
                data = dict(defaults)
                data["headers"] = {}
                data["extra"] = {}
                for k, v in raw.items():
                    if k in fields:
                        data[k] = v
                data["kind"] = MediaKind.from_value(raw.get("kind", "live"))
                data["id"] = str(data.get("id") or "")
                data["name"] = str(data.get("name") or "")
                item.__dict__.update(data)
                items.append(item)
            cats = []
            for c in raw_categories:
                cat = _LocalCategory(c.get("name") or "")
                cat.id = c.get("id")
                cats.append(cat)
            return items, cats, saved_at
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen cache read", exc)
            return None

    def _save_to_cache(self, tab: str, items: Any, categories: Any) -> None:
        """حفظ القائمة في ذاكرة الجهاز في الخلفية (لا تجميد للواجهة)."""
        if not self.data_dir or self.media_source is None:
            return
        items = list(items); categories = list(categories)
        key = self._cache_key(); data_dir = self.data_dir

        def work():
            import time as _time
            started = _time.monotonic()
            try:
                from ..list_cache import save_list
            except ImportError:
                from list_cache import save_list  # type: ignore
            size = save_list(data_dir, key, tab, items, categories)
            append_log("cache", "saved tab=%s items=%d bytes=%d save_s=%.2f" % (
                tab, len(items), size, _time.monotonic() - started))
            return size

        def on_done(result, exc):
            if exc is not None:
                log_exception("MediaScreen cache save", exc)

        try:
            self.run_background(work, on_done, executor=self.executor)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen cache save start", exc)

    def key_0(self) -> Any:
        """0: تحديث القائمة من المصدر بطلب المستخدم وحفظها داخلياً."""
        self._loaded_tabs.discard(self.active_tab)
        if self._is_m3u():
            self.all_items = []
        self.load_tab(self.active_tab, force=True)
        return self.model

    def _load_m3u_items(self) -> List[MediaItem]:
        if self.m3u_loader is not None:
            items = list(self.m3u_loader(self.media_source) or [])
        else:
            items = _m3u_items_for_source(self.media_source)
        for item in items:
            self._stamp_item(item)
        return items

    def _stamp_item(self, item: Any) -> None:
        if self.media_source is not None:
            if not getattr(item, "source_id", None):
                item.source_id = getattr(self.media_source, "id", None)
            if not getattr(item, "source_name", None):
                item.source_name = getattr(self.media_source, "name", None)

    def _invalidate_items_cache(self) -> None:
        self._items_version += 1
        self._visible_cache_key = None
        self._rows_cache_key = None
        self._categories_cache.clear()

    # ------------------------------------------------------------------
    # إعدادات العرض
    # ------------------------------------------------------------------
    def set_items_source(self, items: List[MediaItem]) -> None:
        self.all_items = list(items)
        self.reset_selection()
        self._invalidate_items_cache()
        self._tab_items.clear()
        self._loaded_tabs.clear()
        self._episodes = None
        self._episodes_series = None
        self.refresh()

    def set_tab(self, tab: str) -> None:
        if tab not in _TABS or self.is_closed:
            return
        self.active_tab = tab
        self.reset_selection()
        self._invalidate_items_cache()
        self._episodes = None
        self._episodes_series = None
        if self._needs_remote_load() and (self._is_m3u() and not self.all_items
                                          or not self._is_m3u() and tab not in self._loaded_tabs):
            self.load_tab(tab)
        else:
            self.refresh()

    def set_filter(self, text: str) -> None:
        self.filter_text = text or ""
        self.reset_selection()
        self._invalidate_items_cache()
        self.refresh()

    def set_sort(self, sort_by: str) -> None:
        self.sort_by = sort_by or "name"
        self._invalidate_items_cache()
        self.refresh()

    # ------------------------------------------------------------------
    # التصنيفات
    # ------------------------------------------------------------------
    def categories_for(self, tab: Optional[str] = None) -> List[Any]:
        tab = tab or self.active_tab
        if not self._is_m3u() and (self.provider is not None or self.provider_factory is not None
                                   or self.media_source is not None):
            cats = list(self._tab_categories.get(tab, []))
            try:
                from ..app_settings import load_settings as _ls4
            except ImportError:
                from app_settings import load_settings as _ls4  # type: ignore
            if not _ls4(self.data_dir).get("adult", False):
                cats = [c for c in cats if not any(
                    m in (getattr(c, "name", "") or "").lower()
                    for m in ("adult", "xxx", "+18", "18+", "porn", "كبار"))]
            return cats
        # M3U/ثابت: مجموعات محلية من العناصر نفسها (مخزّنة؛ قائمة كبيرة)
        cache_key = (tab, self._items_version)
        cached = self._categories_cache.get(cache_key)
        if cached is not None:
            return list(cached)
        groups: List[str] = []
        seen = set()
        for item in self._static_tab_items(tab):
            group = (item.group or item.category_name or "").strip()
            if group and group not in seen:
                seen.add(group)
                groups.append(group)
        result = [_LocalCategory(g) for g in sorted(groups, key=str.lower)]
        self._categories_cache[cache_key] = result
        return list(result)

    def current_category(self, tab: Optional[str] = None) -> Optional[Any]:
        tab = tab or self.active_tab
        index = self._category_index.get(tab, 0)
        if index <= 0:
            return None
        categories = self.categories_for(tab)
        if 1 <= index <= len(categories):
            return categories[index - 1]
        return None

    def cycle_category(self, step: int = 1) -> Dict[str, Any]:
        """YELLOW: تدوير فلتر التصنيف (الكل + تصنيفات المزوّد/مجموعات M3U)."""
        if self._episodes is not None:
            self.status = "التصنيف يُغيَّر من قائمة المسلسلات (EXIT للرجوع)"
            self.refresh()
            return self.model
        categories = self.categories_for()
        total = len(categories) + 1
        index = (self._category_index.get(self.active_tab, 0) + step) % total
        self._category_index[self.active_tab] = index
        self.reset_selection()
        self._invalidate_items_cache()
        category = self.current_category()
        self.status = "التصنيف: %s" % (getattr(category, "name", "") if category else "الكل")
        if not self._is_m3u() and self._needs_remote_load():
            # إعادة تحميل من المزوّد بالتصنيف الجديد
            self._loaded_tabs.discard(self.active_tab)
            self.load_tab(self.active_tab, force=True)
        else:
            self.refresh()  # فلترة محلية
        return self.model

    def handle_right(self) -> Dict[str, Any]:
        """RIGHT: التصنيف التالي (أخبار، وثائقي، رياضة...)."""
        return self.cycle_category(1)

    def handle_left(self) -> Dict[str, Any]:
        """LEFT: التصنيف السابق."""
        return self.cycle_category(-1)

    def _category_line(self) -> str:
        categories = self.categories_for()
        category = self.current_category()
        index = self._category_index.get(self.active_tab, 0)
        name = getattr(category, "name", "") if category else "الكل"
        total_rows = len(self.visible_items())
        pos = min(self.selected_index + 1, total_rows) if total_rows else 0
        return "%s — مجموعة %d من %d — قناة %d من %d" % (
            name, index + 1, len(categories) + 1, pos, total_rows)

    def _on_selection_changed(self) -> None:
        _set_component_text(self, "search", self._category_line())
        self._update_groups_column()
        self._update_selected_line()

    def _update_selected_line(self) -> None:
        """اسم القناة المحددة + دليل البرامج الحالي/التالي + الشعار."""
        try:
            item = self.current_item()
            if item is None:
                _set_component_text(self, "selected", "")
                return
            _set_component_text(self, "selected", item.name)
            self._update_info_panel(item)
            self._preview_item(item)
            self._fetch_epg_and_logo(item)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen selected line", exc)

    def _update_info_panel(self, item: Any) -> None:
        try:
            import re as _re
            quality = "—"
            for badge in ("4K", "FHD", "UHD", "HD", "SD"):
                if badge in (item.name or "").upper():
                    quality = badge
                    break
            lines = [item.name,
                     "المجموعة: %s" % (item.group or item.category_name or "—"),
                     "الرقم: %s   الجودة: %s" % (item.number or "—", quality),
                     "المفضلة: %s" % ("نعم" if self._is_favorite(item) else "لا")]
            _set_component_text(self, "info", "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            log_exception("info panel", exc)

    def _layout_video_window(self) -> None:
        """تصغير نافذة الفيديو ووضعها في إطار أعلى اليمين."""
        try:
            component = self["VideoPicture"] if "VideoPicture" in self else None
            instance = getattr(component, "instance", None)
            if instance is not None:
                from enigma import ePoint, eSize
                instance.move(ePoint(1250, 178))
                instance.resize(eSize(620, 350))
                instance.setZPosition(2)
                instance.show()
        except Exception as exc:  # noqa: BLE001
            log_exception("video window layout", exc)

    def _preview_item(self, item: Any) -> None:
        """معاينة حية في نافذة Pig بعد وقوف قصير على القناة."""
        if item is None or not item.stream_url:
            return
        try:
            from ..app_settings import load_settings as _ls
        except ImportError:
            from app_settings import load_settings as _ls  # type: ignore
        if not _ls(self.data_dir).get("preview", False):
            return
        if getattr(self, "_preview_url", None) == item.stream_url:
            return
        self._preview_url = item.stream_url
        url, name = item.stream_url, item.name

        def wait() -> Any:
            import time as _time
            _time.sleep(0.8)
            return url

        def on_done(result: Any, exc: Any) -> None:
            if exc is not None or result != getattr(self, "_preview_url", None):
                return
            try:
                import enigma  # noqa: F401
            except Exception:
                return
            try:
                from ..player.stream_url import enigma_service_reference
            except ImportError:
                from player.stream_url import enigma_service_reference  # type: ignore
            try:
                ref = enigma_service_reference(url, name=name)
                nav = getattr(getattr(self, "session", None), "nav", None)
                if nav is not None and ref is not None:
                    if getattr(self, "_previous_service_ref", None) is None:
                        self._previous_service_ref = nav.getCurrentlyPlayingServiceReference()
                    self._layout_video_window()
                    append_log("preview", "playService %s" % name)
                    nav.playService(ref)
            except Exception as play_exc:  # noqa: BLE001
                log_exception("preview play", play_exc)

        self.run_background(wait, on_done)

    def _fetch_epg_and_logo(self, item: Any) -> None:
        cache = getattr(self, "_epg_cache", None)
        if cache is None:
            cache = self._epg_cache = {}
        key = str(item.id)
        if key in cache:
            _set_component_text(self, "selected", cache[key])
            return
        stream_id = item.stream_id or item.id

        def work() -> Any:
            lines = [item.name]
            provider = self.provider
            if provider is None and self.media_source is not None \
                    and not self._is_m3u():
                try:
                    provider = self._ensure_provider()
                except Exception as prov_exc:  # noqa: BLE001
                    log_exception("epg provider", prov_exc)
            short = getattr(provider, "short_epg", None)
            if not callable(short):
                lines.append("دليل البرامج غير متاح لهذا المصدر")
            if callable(short) and stream_id:
                try:
                    for entry in list(short(str(stream_id), 2) or [])[:2]:
                        title = entry.get("title") or ""
                        try:
                            import base64 as _b64
                            decoded = _b64.b64decode(title, validate=True).decode("utf-8")
                            if decoded.strip():
                                title = decoded
                        except Exception as decode_exc:  # noqa: BLE001
                            log_exception("epg title decode", decode_exc)
                        start = entry.get("start") or entry.get("start_timestamp")
                        when = ""
                        if start:
                            import time as _time
                            try:
                                when = _time.strftime(
                                    "%H:%M", _time.localtime(int(float(start)))) + " "
                            except Exception:
                                when = ""
                        if title:
                            lines.append(when + str(title))
                except Exception:
                    lines.append("دليل البرامج غير متاح من هذا المصدر")
                if len(lines) == 1:
                    lines.append("لا دليل برامج لهذه القناة من الخادم")
            logo_path = None
            if item.logo and self.data_dir:
                try:
                    import hashlib as _hash
                    import os as _os
                    import urllib.request as _url
                    folder = _os.path.join(self.data_dir, "picons")
                    _os.makedirs(folder, exist_ok=True)
                    logo_path = _os.path.join(
                        folder, _hash.sha1(item.logo.encode()).hexdigest()[:16] + ".png")
                    if not _os.path.exists(logo_path):
                        with _url.urlopen(item.logo, timeout=8) as resp:
                            data = resp.read(512000)
                        with open(logo_path, "wb") as fh:
                            fh.write(data)
                except Exception:
                    logo_path = None
            return "\n".join(lines), logo_path

        def on_done(result: Any, exc: Any) -> None:
            if exc is not None or not result:
                return
            text, logo_path = result
            cache[key] = text
            current = self.current_item()
            if current is not None and str(current.id) == key:
                _set_component_text(self, "selected", text)
                if logo_path:
                    component = self["cover"] if "cover" in self else None
                    for target in (component, getattr(component, "instance", None)):
                        setter = getattr(target, "setPixmapFromFile", None)
                        if callable(setter):
                            try:
                                setter(logo_path)
                                break
                            except Exception as logo_exc:  # noqa: BLE001
                                log_exception("logo display", logo_exc)

        self.run_background(work, on_done)

    def _record_recent(self, item: Any) -> None:
        if not self.data_dir:
            return
        try:
            import json as _json
            import os as _os
            path = _os.path.join(self.data_dir, "recent.json")
            recent = []
            try:
                with open(path, encoding="utf-8") as fh:
                    recent = _json.load(fh)
            except Exception:
                recent = []
            entry = {"id": item.id, "name": item.name,
                      "kind": item.kind.value, "stream_url": item.stream_url,
                      "logo": item.logo, "group": item.group}
            recent = [r for r in recent if r.get("name") != item.name]
            recent.insert(0, entry)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                _json.dump(recent[:50], fh, ensure_ascii=False)
            _os.chmod(tmp, 0o600)
            _os.replace(tmp, path)
        except Exception as exc:  # noqa: BLE001
            log_exception("record recent", exc)

    def _update_groups_column(self) -> None:
        """عمود المجموعات بجانب القنوات؛ نافذة تنزلق مع المجموعة المحددة."""
        try:
            categories = self.categories_for()
            current = self._category_index.get(self.active_tab, 0)
            total = len(self._static_tab_items(self.active_tab)) \
                if self._is_m3u() else len(self.visible_items())
            names = ["الكل (%d)" % total] + \
                [str(getattr(c, "name", c)) for c in categories]
            try:
                from ..app_settings import load_settings as _ls_groups
            except ImportError:
                from app_settings import load_settings as _ls_groups  # type: ignore
            page = max(4, int(_ls_groups(self.data_dir).get(
                "rows_groups", 8) or 8))
            start = max(0, min(current - page // 2, len(names) - page))
            lines = []
            for index in range(start, min(start + page, len(names))):
                marker = ">>" if current == index else "  "
                lines.append("%s %s" % (marker, names[index][:30]))
            _set_component_text(self, "groups", "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            log_exception("groups column", exc)

    def key_8(self) -> Any:
        """8: بحث بالاسم داخل القنوات بلوحة مفاتيحنا."""
        try:
            from .keyboard_screen import KeyboardScreen
        except ImportError:  # pragma: no cover
            from ui.keyboard_screen import KeyboardScreen  # type: ignore
        def done(text: Any) -> None:
            self.set_filter(str(text or ""))
            self.status = "بحث: %s (%d)" % (self.filter_text,
                                            len(self.visible_items()))
            self.refresh()
        if self._session_can_open():
            return self._session_open(KeyboardScreen, title="بحث بالاسم",
                                      text=self.filter_text, on_done=done)
        return KeyboardScreen(session=None, title="بحث بالاسم",
                              text=self.filter_text, on_done=done)

    def key_9(self) -> Any:
        """9/ضغط مطوّل: قائمة إجراءات القناة/الفيلم المحدد."""
        item = self.current_item()
        if item is None:
            return self.model
        try:
            from .context_menu import ContextMenuScreen
        except ImportError:  # pragma: no cover
            from ui.context_menu import ContextMenuScreen  # type: ignore
        try:
            from ..local_edits import load_edits as _load_edits
        except ImportError:
            from local_edits import load_edits as _load_edits  # type: ignore
        _startup = _load_edits(self.data_dir).get("startup_channel") or {}
        _is_startup = str(_startup.get("id")) == str(item.id)
        actions = [("play", "تشغيل"),
                   ("startup", "إزالة قناة البداية" if _is_startup else "قناة بداية التشغيل"),
                   ("favorite", "مفضلة"),
                   ("rename", "إعادة تسمية"), ("info", "معلومات"),
                   ("hide", "إخفاء من القائمة")]
        if self._session_can_open():
            return self._session_open(
                ContextMenuScreen, title=item.name, actions=actions, data_dir=self.data_dir,
                on_choice=lambda c: self._context_action(item, c))
        return ContextMenuScreen(session=None, title=item.name,
                                 actions=actions,
                                 on_choice=lambda c: self._context_action(item, c))

    def _context_action(self, item: Any, choice: str) -> Any:
        try:
            from ..local_edits import save_edit
        except ImportError:
            from local_edits import save_edit  # type: ignore
        if choice == "play":
            return self.play_item(item)
        if choice == "startup":
            try:
                from ..local_edits import load_edits as _le
            except ImportError:
                from local_edits import load_edits as _le  # type: ignore
            current = _le(self.data_dir).get("startup_channel") or {}
            if str(current.get("id")) == str(item.id):
                save_edit(self.data_dir, "startup_channel", id=None, name=None,
                          stream_url=None)
                self.status = "أُزيلت قناة البداية"
            else:
                save_edit(self.data_dir, "startup_channel",
                          name=item.name, stream_url=item.stream_url,
                          source_id=item.source_id, id=item.id)
                self.status = "قناة بداية التشغيل: %s" % item.name
            self.refresh()
            return self.model
        if choice == "favorite":
            return self.toggle_item_favorite(item)
        if choice == "info":
            return self.key_info()
        if choice == "hide":
            save_edit(self.data_dir, "item|%s|%s" % (item.source_id, item.id),
                      hidden=True)
            self._invalidate_items_cache()
            self.refresh()
            return self.model
        if choice == "rename":
            def done(name: Any) -> None:
                if name:
                    save_edit(self.data_dir,
                              "item|%s|%s" % (item.source_id, item.id),
                              name=str(name))
                    item.name = str(name)
                    self._invalidate_items_cache()
                self.refresh()
            try:
                from .keyboard_screen import KeyboardScreen as VirtualKeyBoard
                if self._session_can_open():
                    return self._session_open(VirtualKeyBoard, title="إعادة تسمية", text=item.name, on_done=done)
            except Exception as exc:  # noqa: BLE001
                log_exception("VirtualKeyBoard rename item", exc)
            self.status = "لوحة المفاتيح غير متاحة على هذه الصورة"
            self.refresh()
        return self.model

    def key_1(self) -> Any:
        """1: تفضيل القناة/العنصر الحالي."""
        current = self.current_item()
        if current is None:
            self.status = "لا عنصر محدد"
            self.refresh()
            return self.model
        return self.toggle_item_favorite(current)

    def key_7(self) -> Any:
        """7: إظهار المفضلة."""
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
            self.status = "لا مفضلة بعد — اضغط 1 على قناة لإضافتها"
            self.refresh()
            return self.model
        self.set_items_source(items)
        self.status = "المفضلة"
        self.refresh()
        return self.model

    def key_5(self) -> Any:
        """5: معلومات القناة."""
        return self.key_info()

    def key_6(self, confirmed: bool = False) -> Any:
        """6: مسح السجل فقط."""
        if not confirmed and self.session is not None and hasattr(
                self.session, "openWithCallback"):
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
            import os as _os
            with open(_os.path.join(self.data_dir, "recent.json"), "w",
                      encoding="utf-8") as fh:
                fh.write("[]")
        except Exception as exc:  # noqa: BLE001
            log_exception("clear recent", exc)
        self.status = "مُسح السجل"
        self.refresh()
        return self.model

    def key_2(self) -> Any:
        """2: آخر ما شاهدت من هذا المصدر."""
        try:
            from ..providers.media import MediaItem, MediaKind
        except ImportError:
            from providers.media import MediaItem, MediaKind  # type: ignore
        recent = []
        if self.data_dir:
            try:
                import json as _json
                import os as _os
                with open(_os.path.join(self.data_dir, "recent.json"),
                          encoding="utf-8") as fh:
                    recent = _json.load(fh)
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen.key_2 recent", exc)
                recent = []
        items = [MediaItem(id=str(r.get("id") or r.get("name")),
                           name=r.get("name") or "",
                           kind=MediaKind.from_value(r.get("kind") or "live"),
                           stream_url=r.get("stream_url"),
                           logo=r.get("logo"), group=r.get("group"))
                 for r in recent]
        if not items:
            self.status = "لا مشاهدات سابقة بعد"
            self.refresh()
            return self.model
        self.set_items_source(items)
        self.status = "آخر ما شاهدت"
        self.refresh()
        return self.model

    def key_3(self) -> Any:
        """3: تدوير الترتيب اسم/رقم/تقييم."""
        order = ["name", "number", "rating"]
        index = (order.index(self.sort_by) + 1) % len(order) \
            if self.sort_by in order else 0
        self.set_sort(order[index])
        self.status = "الترتيب: %s" % {"name": "الاسم", "number": "الرقم",
                                        "rating": "التقييم"}[order[index]]
        self.refresh()
        return self.model

    # ------------------------------------------------------------------
    # العناصر الظاهرة / النموذج
    # ------------------------------------------------------------------
    def _static_tab_items(self, tab: str) -> List[MediaItem]:
        kinds = _TAB_KINDS.get(tab, ())
        return [i for i in self.all_items if i.kind in kinds]

    def visible_items(self) -> List[MediaItem]:
        """العناصر الظاهرة مع Cache: الفرز/الفلترة مرة واحدة لكل تغيير فعلي.

        قبل ذلك كان كل `current_item` وكل `refresh` يعيد فرز قائمة قد
        تضم عشرات آلاف القنوات على خيط الواجهة.
        """
        category = self.current_category() if self._episodes is None else None
        key = (self._items_version, self.active_tab, self.filter_text, self.sort_by,
               id(self._episodes) if self._episodes is not None else None,
               str(getattr(category, "id", "")) if category is not None else "")
        if key == self._visible_cache_key:
            return self._visible_cache
        if self._episodes is not None:
            items = list(self._episodes)
        elif not self._is_m3u() and self.active_tab in self._tab_items:
            items = list(self._tab_items[self.active_tab])
        else:
            items = self._static_tab_items(self.active_tab)
            if category is not None:
                name = getattr(category, "name", "")
                items = [i for i in items
                         if (i.group or i.category_name or "") == name
                         or str(i.category_id or "") == str(getattr(category, "id", ""))]
        try:
            from ..local_edits import load_edits
        except ImportError:
            from local_edits import load_edits  # type: ignore
        edits = load_edits(self.data_dir)
        try:
            from ..app_settings import load_settings as _ls2
        except ImportError:
            from app_settings import load_settings as _ls2  # type: ignore
        hide_adult = not _ls2(self.data_dir).get("adult", False)
        if edits or hide_adult:
            kept = []
            for i in items:
                edit = edits.get("item|%s|%s" % (i.source_id, i.id)) or {} \
                    if edits else {}
                if edit.get("hidden"):
                    continue
                if hide_adult:
                    group = (i.group or i.category_name or "").lower()
                    if any(mark in group for mark in
                           ("adult", "xxx", "+18", "18+", "porn", "كبار")):
                        continue
                if edit.get("name"):
                    i.name = edit["name"]
                kept.append(i)
            items = kept
        if self.filter_text:
            needle = self.filter_text.lower()
            items = [i for i in items if needle in (i.name or "").lower()]
        result = self._sorted(items)
        self._visible_cache_key = key
        self._visible_cache = result
        return result

    def _sorted(self, items: List[MediaItem]) -> List[MediaItem]:
        key = self.sort_by
        if key == "rating":
            return sorted(items, key=lambda i: (i.rating or 0.0), reverse=True)
        if key == "year":
            return sorted(items, key=lambda i: (i.year or ""), reverse=True)
        if key == "number":
            return sorted(items, key=lambda i: (i.number or 0))
        if self._episodes is not None:
            return sorted(items, key=lambda i: (i.season or 0, i.episode or 0,
                                                (i.name or "").lower()))
        return sorted(items, key=lambda i: (i.name or "").lower())

    def build_model(self) -> Dict[str, Any]:
        vis = self.visible_items()
        category = self.current_category()
        rows_key = (self._visible_cache_key, self._items_version)
        if rows_key == self._rows_cache_key:
            rows = self._rows_cache
        else:
            rows = _LazyRows(vis, self._row)
            self._rows_cache_key = rows_key
            self._rows_cache = rows
        return {
            "title": self.title_text,
            "active_tab": self.active_tab,
            "tabs": list(_TABS),
            "tab_labels": [_TAB_LABELS[t] for t in _TABS],
            "count": len(vis),
            "items": rows,
            "filter": self.filter_text,
            "sort_by": self.sort_by,
            "loading": bool(self.loading),
            "error": self.error,
            "status": self.status,
            "message": self.last_message,
            "mode": "episodes" if self._episodes is not None else "list",
            "series_name": self._episodes_series.name if self._episodes_series else None,
            "category": ({"id": str(getattr(category, "id", "")),
                          "name": getattr(category, "name", "")} if category else None),
            "categories": [{"id": str(getattr(c, "id", "")), "name": getattr(c, "name", "")}
                           for c in self.categories_for()],
            "source": ({"name": getattr(self.media_source, "name", ""),
                        "type": _source_type_name(self.media_source),
                        "url": safe_url_label(getattr(self.media_source, "url", ""))}
                       if self.media_source is not None else None),
            "provider": getattr(self.provider, "provider_type", None)
                        or getattr(self.provider, "provider", None),
        }

    def _row(self, item: MediaItem) -> Dict[str, Any]:
        key = key_for_media_item(item)
        resume = self.resume_manager.get(key) if self.resume_manager else None
        return {
            "name": _clean_channel_name(item.name), "kind": item.kind.value, "id": item.id, "logo": item.logo,
            "group": item.group or item.category_name, "rating": item.rating, "year": item.year,
            "number": item.number,
            # لا رابط كامل في العرض/النموذج: منقّح + تسمية مضيف آمنة فقط
            "stream_url": redact_url(item.stream_url),
            "url": safe_url_label(item.stream_url),
            "can_resume": bool(self.resume_manager and self.resume_manager.can_resume(key)),
            "resume_position": resume.position_seconds if resume else 0.0,
            "progress_percent": resume.progress_percent if resume else None,
            "is_favorite": self._is_favorite(item),
        }

    def refresh(self) -> Dict[str, Any]:
        if self.is_closed:
            return self.model
        self.model = self.build_model()
        rows = self.model["items"]
        if not rows and self.loading:
            rows = [{"name": "جارٍ التحميل…", "type": _TAB_LABELS[self.active_tab], "url": ""}]
        elif not rows and self.error:
            rows = [{"name": "خطأ: %s" % self.error, "type": "Error", "url": ""}]
        self.set_items(rows)
        _set_component_text(self, "title", self.title_text)
        tabs_text = "   ".join(
            "[%s]" % _TAB_LABELS[t] if t == self.active_tab else _TAB_LABELS[t] for t in _TABS)
        if self._episodes_series is not None:
            tabs_text = "حلقات: %s" % self._episodes_series.name
        _set_component_text(self, "tabs", tabs_text)
        _set_component_text(self, "search", self._category_line())
        self._update_groups_column()
        self._update_selected_line()
        status = self.error or self.status or self.last_message
        _set_component_text(self, "status", status)
        return self.model

    # ------------------------------------------------------------------
    # العنصر الحالي / المفضلة
    # ------------------------------------------------------------------
    def current_item(self) -> Optional[MediaItem]:
        """العنصر المحدد بفهرسنا الخاص أولاً لا تحديد MenuList الداخلي.

        على الجهاز قد يعيد getCurrentIndex صفراً دائماً فلا يُدخل إلا
        العنصر الأول؛ فهرسنا (_selected_index) هو المرجع.
        """
        try:
            visible = self.visible_items()
            if not visible:
                return None
            index = max(0, min(self.selected_index, len(visible) - 1))
            return visible[index]
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.current_item", exc)
            return None

    def _favorite_for(self, item: MediaItem) -> Favorite:
        kind = {MediaKind.LIVE: FavoriteKind.CHANNEL, MediaKind.RADIO: FavoriteKind.CHANNEL,
                MediaKind.MOVIE: FavoriteKind.MOVIE, MediaKind.SERIES: FavoriteKind.SERIES,
                MediaKind.EPISODE: FavoriteKind.EPISODE}.get(item.kind, FavoriteKind.CHANNEL)
        source_id = item.source_id or getattr(self.media_source, "id", None)
        external_id = item.stream_id or item.id or None
        return Favorite(
            id="", key=Favorite.make_key(kind, source_id, external_id, None, item.name),
            kind=kind, name=item.name, source_id=source_id,
            source_name=item.source_name or getattr(self.media_source, "name", None),
            external_id=external_id,
            url=safe_url_label(item.stream_url) or None,  # لا رابط بأسرار في التخزين
            logo=item.logo, group=item.group or item.category_name)

    def _is_favorite(self, item: MediaItem) -> bool:
        if not self.storage:
            return False
        try:
            return bool(self.storage.is_favorite(self._favorite_for(item).key))
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen._is_favorite", exc)
            return False

    def toggle_item_favorite(self, item: MediaItem) -> bool:
        if not self.storage:
            self.show_message("المفضلة", "التخزين غير متاح")
            self.refresh()
            return False
        added = bool(self.storage.toggle_favorite(self._favorite_for(item)))
        self._rows_cache_key = None
        self.show_message("المفضلة", "%s: %s" % (
            "أُضيفت إلى المفضلة" if added else "أُزيلت من المفضلة", item.name))
        self.refresh()
        return added

    # ------------------------------------------------------------------
    # التشغيل / الحلقات
    # ------------------------------------------------------------------
    def _session_can_open(self) -> bool:
        return getattr(self, "session", None) is not None and callable(getattr(self.session, "open", None))

    def _session_open(self, screen_cls: Any, *args: Any, **kwargs: Any) -> Any:
        if not self._session_can_open():
            return None
        try:
            return self.session.open(screen_cls, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.session.open", exc, show_message=True, session=self.session)
            return None

    def key_ok(self) -> Any:
        """OK: مسلسل → حلقاته؛ عنصر قابل للتشغيل → حلّ الرابط ثم تشغيل."""
        if getattr(self, "_shortcut_focus", None) is not None:
            return self._shortcut_activate()
        try:
            if self.is_closed or self._playback_pending or self._player_active or self._fallback_playing:
                return self.last_playback
            current = self.current_item()
            if current is None:
                if self.error:
                    self.show_message("خطأ", self.error)
                self.refresh()
                return None
            if current.kind == MediaKind.SERIES and self._episodes is None:
                return self.open_series(current)
            return self.play_item(current)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_ok", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def open_series(self, item: MediaItem) -> Any:
        """تحميل حلقات مسلسل في الخلفية وعرضها (Cancel يرجع للقائمة)."""
        if self.is_closed or self._playback_pending or self._player_active:
            return self.model
        self._load_seq += 1
        seq = self._load_seq
        self.loading = True
        self.error = None
        self.status = "جارٍ تحميل حلقات %s…" % item.name
        self.refresh()

        def work() -> List[MediaItem]:
            provider = self._ensure_provider()
            series_info = getattr(provider, "series_info", None)
            if not callable(series_info):
                raise ValueError("المزوّد لا يدعم حلقات المسلسلات")
            series = series_info(item.stream_id or item.id)
            episodes: List[MediaItem] = []
            for season in getattr(series, "seasons", []) or []:
                for ep in getattr(season, "episodes", []) or []:
                    episodes.append(self._episode_item(item, season, ep))
            return episodes

        def on_done(result: Any, exc: Optional[BaseException]) -> None:
            if seq != getattr(self, "_load_seq", -1) or self.is_closed:
                return
            self.loading = False
            if exc is not None:
                self.error = redact_text(str(exc)) or exc.__class__.__name__
                self.status = "خطأ في تحميل الحلقات"
                log_exception("MediaScreen.open_series", exc if isinstance(exc, Exception) else None)
            else:
                self.error = None
                self.status = ""
                self._episodes = list(result)
                self._episodes_series = item
                self.reset_selection()
            self._invalidate_items_cache()
            self.refresh()

        self.run_background(work, on_done, executor=self.executor)
        return self.model

    def _episode_item(self, series_item: MediaItem, season: Any, ep: Any) -> MediaItem:
        extra = getattr(ep, "extra", None) or {}
        cmd = getattr(ep, "cmd", None) or (extra.get("cmd") if isinstance(extra, dict) else None)
        season_number = getattr(ep, "season", None)
        if season_number is None:
            season_number = getattr(season, "number", None)
        title = getattr(ep, "title", None) or getattr(ep, "name", "") or ""
        return MediaItem(
            id=str(getattr(ep, "id", "") or ""),
            name=title, kind=MediaKind.EPISODE,
            provider=series_item.provider, source_id=series_item.source_id,
            source_name=series_item.source_name,
            stream_url=getattr(ep, "stream_url", None),
            stream_id=getattr(ep, "stream_id", None), cmd=cmd,
            logo=getattr(ep, "logo", None) or series_item.logo,
            description=getattr(ep, "description", None),
            duration=getattr(ep, "duration", None),
            container_extension=getattr(ep, "container_extension", None),
            series_id=series_item.stream_id or series_item.id,
            season=season_number, episode=getattr(ep, "episode", None),
            extra=dict(extra) if isinstance(extra, dict) else {})

    def play_item(self, item: MediaItem, *, restart: bool = False) -> Any:
        """حلّ رابط التشغيل في الخلفية ثم فتح MoviePlayer (أو سقوط آمن).

        ضغط OK المتكرر أثناء التجهيز/التشغيل يُهمل حتى لا تُفتح عدة
        مشغّلات فوق بعضها وتعلّق النافيقيشن.
        """
        if self.is_closed or self._playback_pending or self._player_active or self._fallback_playing:
            return self.last_playback
        self._playback_pending = True
        self._playing_item = item
        self._record_recent(item)
        # قائمة التشغيل كما هي ظاهرة الآن، وفهرس العنصر فيها، حتى
        # يتنقّل المشغّل (up/down/CH) داخلها لا في قنوات الجهاز.
        self._playlist_snapshot = list(self.visible_items())
        try:
            self._playlist_index = self._playlist_snapshot.index(item)
        except ValueError:
            self._playlist_index = 0
            if item not in self._playlist_snapshot:
                self._playlist_snapshot = [item]
        self._load_seq += 1
        seq = self._load_seq
        self.loading = True
        self.error = None
        self.status = "جارٍ تجهيز رابط %s…" % item.name
        self.refresh()

        def work() -> Any:
            url = self._resolve_stream_url(item)
            if not url:
                raise ValueError("لا رابط بث لهذا العنصر")
            return self.playback_for(item, restart=restart, resolved_url=url)

        def on_done(result: Any, exc: Optional[BaseException]) -> None:
            if seq != getattr(self, "_load_seq", -1) or self.is_closed:
                self._playback_pending = False
                return
            self.loading = False
            self._playback_pending = False
            if exc is not None:
                self.error = redact_text(str(exc)) or exc.__class__.__name__
                self.status = "تعذّر التشغيل"
                log_exception("MediaScreen.play_item", exc if isinstance(exc, Exception) else None)
                self.show_message("خطأ في التشغيل", self.error)
            else:
                self.error = None
                self.status = ""
                self.last_playback = result
                self._start_playback(result)
            self.refresh()

        self.run_background(work, on_done, executor=self.executor)
        return self.last_playback

    def _resolve_stream_url(self, item: MediaItem) -> Optional[str]:
        """Stalker: resolve_stream_url/create_link؛ غيره: stream_url الجاهز."""
        provider = self.provider
        if provider is None and (self.provider_factory is not None or self.media_source is not None) \
                and not self._is_m3u():
            provider = self._ensure_provider()
        if provider is not None:
            resolve = getattr(provider, "resolve_stream_url", None)
            if callable(resolve) and (getattr(item, "cmd", None) or not item.stream_url):
                url = resolve(item)
                if url:
                    return _extract_url(url)
            create_link = getattr(provider, "create_link", None)
            if callable(create_link) and getattr(item, "cmd", None):
                url = create_link(item.cmd)
                if url:
                    return _extract_url(url)
        return item.stream_url

    def _capture_previous_service(self, nav: Any) -> Any:
        getter = getattr(nav, "getCurrentlyPlayingServiceReference", None)
        if callable(getter):
            try:
                return getter()
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen previous service", exc)
        return None

    def _start_playback(self, playback: Any) -> bool:
        """فتح MoviePlayer القياسي؛ سقوط إلى playService عند غيابه فقط.

        MoviePlayer يعطي شريط معلومات وإيقافاً وخروجاً قياسياً بـEXIT،
        وإغلاقه يرجع لقائمة القنوات. التشغيل المباشر من شاشة القائمة
        كان يترك القائمة فوق الفيديو بلا تحكم قياسي.
        """
        position = float(playback.extra.get("start_position_seconds") or 0.0)
        self.pending_seek_seconds = position
        session = getattr(self, "session", None)
        nav = getattr(session, "nav", None) if session is not None else None
        if nav is None or not callable(getattr(nav, "playService", None)):
            playback.extra["seek_applied"] = False
            playback.extra["pending_seek_seconds"] = position
            playback.extra["player"] = "none"
            return False
        # لا نمرّر خدمة غير صالحة لطبقة C++ أبداً: مخطط معروف + مرجع صالح
        url = (playback.url or "").strip()
        scheme = url.split(":", 1)[0].lower() if ":" in url else ""
        if scheme not in ("http", "https", "rtsp", "rtmp", "udp", "rtp"):
            self.error = "رابط بث غير صالح"
            self.show_message("خطأ في التشغيل", self.error)
            return False
        try:
            from enigma import eServiceReference  # type: ignore
            ref = eServiceReference(playback.service_reference)
            valid = getattr(ref, "valid", None)
            if callable(valid) and not valid():
                raise ValueError("مرجع خدمة غير صالح")
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen eServiceReference", exc, show_message=True, session=session)
            self.error = redact_text(str(exc))
            return False

        previous = self._capture_previous_service(nav)
        self._previous_service_ref = previous

        # 1) مشغّلنا الخاص (MoviePlayer + تنقّل up/down/CH داخل القائمة)
        open_with_callback = getattr(session, "openWithCallback", None)
        player_cls = None
        try:
            try:
                from .player_screen import ChannelPlayerScreen, MOVIEPLAYER_AVAILABLE
            except ImportError:  # pragma: no cover
                from ui.player_screen import ChannelPlayerScreen, MOVIEPLAYER_AVAILABLE  # type: ignore
            if MOVIEPLAYER_AVAILABLE:
                player_cls = ChannelPlayerScreen
        except Exception as exc:  # noqa: BLE001 - جرّب MoviePlayer القياسي
            log_exception("MediaScreen ChannelPlayer import", exc)
        if player_cls is not None and callable(open_with_callback):
            try:
                self._player_active = True
                note_playback_started(session, previous, ref, managed_by_movieplayer=True)
                # موضعياً فقط: openWithCallback في بعض صور OpenATV لا
                # يقبل kwargs فيرمي TypeError ويسقط لـMoviePlayer القياسي
                # الذي يفتح Movie Selection عند up/down.
                open_with_callback(
                    self._on_movieplayer_closed, player_cls, ref,
                    list(self._playlist_snapshot),
                    self._playlist_index,
                    self._zap_resolve_async,
                    self._on_player_index_changed,
                    self._save_resume_position)
                playback.extra["player"] = "channelplayer"
                append_log("playback.player", "ChannelPlayerScreen opened")
                append_log("playback.start", "ChannelPlayer %s" % playback.name)
                if position > 0:
                    self._schedule_seek(position)
                return True
            except Exception as exc:  # noqa: BLE001 - جرّب MoviePlayer القياسي
                self._player_active = False
                note_playback_stopped()
                log_exception("MediaScreen ChannelPlayer open", exc)

        # 2) MoviePlayer القياسي عبر openWithCallback
        movie_player = None
        try:
            from Screens.InfoBar import MoviePlayer  # type: ignore
            movie_player = MoviePlayer
        except Exception as exc:  # noqa: BLE001 - غيابه يعني سقوطاً آمناً لا خطأ
            log_exception("MediaScreen MoviePlayer import", exc)
        if movie_player is not None and callable(open_with_callback):
            try:
                self._player_active = True
                note_playback_started(session, previous, ref, managed_by_movieplayer=True)
                open_with_callback(self._on_movieplayer_closed, movie_player, ref)
                playback.extra["player"] = "movieplayer"
                append_log("playback.player", "MoviePlayer (standard) opened")
                append_log("playback.start", "MoviePlayer %s" % playback.name)
                if position > 0:
                    self._schedule_seek(position)
                return True
            except Exception as exc:  # noqa: BLE001 - جرّب السقوط الآمن
                self._player_active = False
                note_playback_stopped()
                log_exception("MediaScreen MoviePlayer open", exc)

        # 3) سقوط آمن: playService + إخفاء شاشة القائمة؛ EXIT يوقف ويستعيد
        try:
            nav.playService(ref)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen playService", exc, show_message=True, session=session)
            self.error = redact_text(str(exc))
            return False
        self._fallback_playing = True
        append_log("playback.player", "playService fallback opened")
        note_playback_started(session, previous, ref, managed_by_movieplayer=False)
        playback.extra["player"] = "playservice-fallback"
        hide = getattr(self, "hide", None)
        if callable(hide):
            try:
                hide()
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen hide for playback", exc)
        applied = self._apply_seek(position) if position > 0 else False
        playback.extra["seek_applied"] = applied
        playback.extra["pending_seek_seconds"] = 0.0 if applied else position
        if position > 0 and not applied:
            self._schedule_seek(position)
        return True

    def _zap_resolve_async(self, item: MediaItem,
                           on_done: Callable[[Any, Optional[BaseException]], None]) -> None:
        """حلّ رابط عنصر zap في الخلفية؛ التسليم لخيط الواجهة دائماً."""
        def work() -> Any:
            url = self._resolve_stream_url(item)
            if not url:
                raise ValueError("لا رابط بث لهذا العنصر")
            return self.playback_for(item, resolved_url=url)

        def done(result: Any, exc: Optional[BaseException]) -> None:
            if exc is None and result is not None:
                self.last_playback = result
            on_done(result, exc)

        self.run_background(work, done, executor=self.executor)

    def _on_player_index_changed(self, index: int, item: MediaItem,
                                 playback: Any = None) -> None:
        """مزامنة المشغّل مع القائمة: العنصر الحالي وتحديد القائمة."""
        self._playlist_index = int(index)
        self._playing_item = item
        if playback is not None:
            self.last_playback = playback
            position = float(playback.extra.get("start_position_seconds") or 0.0)
            if position > 0:
                self._schedule_seek(position)
        self._sync_list_selection(int(index))

    def _sync_list_selection(self, index: int) -> None:
        """مزامنة فهرسنا والتحديد البصري مع قناة المشغّل الحالية."""
        self.select_index(int(index))

    def _stop_seek_timer(self) -> None:
        # إبطال أي seek مجدول (مؤقّت أو قائمة UI) بجيل جديد
        self._seek_generation = getattr(self, "_seek_generation", 0) + 1
        self._seek_timer = None

    def _on_movieplayer_closed(self, *args: Any) -> None:
        """إغلاق MoviePlayer: حفظ الاستئناف، استعادة السابقة، رجوع للقائمة."""
        self._player_active = False
        self._stop_seek_timer()
        self._save_resume_position()
        session = getattr(self, "session", None)
        nav = getattr(session, "nav", None) if session is not None else None
        previous = self._previous_service_ref
        self._previous_service_ref = None
        note_playback_stopped()
        if nav is not None and previous is not None:
            try:
                now = self._capture_previous_service(nav)
                # MoviePlayer نفسه قد يكون استعادها؛ لا نعيد تشغيلها ثانية
                if now is None or str(now) != str(previous):
                    nav.playService(previous)
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen restore previous service", exc)
        if not self.is_closed:
            self.status = ""
            self._selected_index = int(self._playlist_index)
            self.refresh()
            self._sync_list_selection(self._playlist_index)

    def _stop_fallback_playback(self) -> bool:
        """EXIT أثناء سقوط playService: إيقاف/استعادة وإظهار القائمة."""
        if not self._fallback_playing:
            return False
        self._save_resume_position()
        self._stop_seek_timer()
        self._fallback_playing = False
        self._previous_service_ref = None
        stop_unmanaged_playback(getattr(self, "session", None))
        show = getattr(self, "show", None)
        if callable(show):
            try:
                show()
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen show after playback", exc)
        self.status = ""
        self.refresh()
        return True

    def _save_resume_position(self) -> None:
        """حفظ موضع المشاهدة الحالي إن أمكن (قبل استعادة الخدمة السابقة)."""
        item = self._playing_item
        if item is None or self.resume_manager is None:
            return
        session = getattr(self, "session", None)
        nav = getattr(session, "nav", None) if session is not None else None
        if nav is None:
            return
        try:
            service = nav.getCurrentService() if callable(getattr(nav, "getCurrentService", None)) else None
            seekable = service.seek() if service is not None and callable(getattr(service, "seek", None)) else None
            getter = getattr(seekable, "getPlayPosition", None) if seekable is not None else None
            if not callable(getter):
                return
            result = getter()
            pts = result[1] if isinstance(result, (tuple, list)) and len(result) > 1 else result
            seconds = float(pts) / 90000.0
            if seconds > 0:
                duration = float(getattr(item, "duration", 0) or 0) or None
                self.resume_manager.save(
                    key_for_media_item(item), seconds, duration_seconds=duration,
                    name=item.name, kind=item.kind.value)
                self._rows_cache_key = None
        except Exception as exc:  # noqa: BLE001 - الحفظ لا يكسر الخروج
            log_exception("MediaScreen save resume", exc)

    def _on_close(self) -> None:
        """إغلاق شاشة الوسائط: إبطال التحميلات وإيقاف سقوط غير مُدار."""
        self._load_seq += 1
        self._playback_pending = False
        if self._fallback_playing:
            self._fallback_playing = False
            stop_unmanaged_playback(getattr(self, "session", None))
        # MoviePlayer المفتوح يدير نفسه؛ لا نوقف خدمته من تحت الشاشة

    def _apply_seek(self, position_seconds: float) -> bool:
        """محاولة seek عبر واجهة الخدمة الحالية (PTS بـ 90kHz)."""
        if self.is_closed:
            return False
        session = getattr(self, "session", None)
        nav = getattr(session, "nav", None) if session is not None else None
        if nav is None or position_seconds <= 0:
            return False
        try:
            service = nav.getCurrentService() if callable(getattr(nav, "getCurrentService", None)) else None
            seekable = service.seek() if service is not None and callable(getattr(service, "seek", None)) else None
            if seekable is not None and callable(getattr(seekable, "seekTo", None)):
                seekable.seekTo(int(position_seconds * 90000))
                self.pending_seek_seconds = 0.0
                return True
            if callable(getattr(nav, "seekTo", None)):
                nav.seekTo(int(position_seconds * 90000))
                self.pending_seek_seconds = 0.0
                return True
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen seek", exc)
        return False

    def _schedule_seek(self, position_seconds: float) -> None:
        """إعادة محاولة seek بعد بدء التشغيل عبر مسار تسليم خيط الواجهة.

        يستخدم `_deliver_after` (API مؤقّت حقيقية + قائمة انتظار عند
        الفشل) فلا يُلمس المشغّل من خيط عامل أبداً.
        """
        self._seek_generation = getattr(self, "_seek_generation", 0) + 1
        generation = self._seek_generation

        def _fire() -> None:
            if generation != getattr(self, "_seek_generation", 0):
                return
            if not self.is_closed and (self._player_active or self._fallback_playing):
                self._apply_seek(position_seconds)

        if not _deliver_after(self, 1500, _fire):
            _fire()  # خارج Enigma2 فقط (اختبارات)

    def playback_for(self, item: MediaItem, *, restart: bool = False, provider: Any = None,
                     resolved_url: Optional[str] = None):
        """بناء `StreamPlayback`؛ مع `restart` يُبدأ من البداية، وإلا يُستأنف."""
        if resolved_url:
            pb = from_media_item(item, mode=self.player_mode, stream_url=resolved_url)
        else:
            pb = resolve_player_url(item, provider=provider, mode=self.player_mode)
        key = key_for_media_item(item)
        if not restart and self.resume_manager and self.resume_manager.can_resume(key):
            pb.extra["start_position_seconds"] = self.resume_manager.resume_position(key) or 0.0
        else:
            pb.extra["start_position_seconds"] = 0.0
        pb.extra["resume_mode"] = "restart" if restart else "resume"
        return pb

    def resume_options(self, item: MediaItem) -> Dict[str, Any]:
        """خيارات واضحة: `resume` من آخر نقطة أو `restart` من البداية."""
        key = key_for_media_item(item)
        if self.resume_manager:
            return self.resume_manager.choice(key).to_dict()
        return {"key": key, "has_resume": False, "mode": "restart"}

    # ------------------------------------------------------------------
    # أزرار
    # ------------------------------------------------------------------
    def key_cancel(self) -> Any:
        """EXIT: إيقاف سقوط التشغيل، أو رجوع من الحلقات، ثم إغلاق نظيف."""
        if getattr(self, "_shortcut_focus", None) is not None:
            self._shortcut_focus = None
            self._update_shortcut_focus()
            return self.model
        if self._fallback_playing:
            self._stop_fallback_playback()
            return self.model
        if self._episodes is not None:
            self._episodes = None
            self._episodes_series = None
            self.status = ""
            self.reset_selection()
            self._invalidate_items_cache()
            self.refresh()
            return self.model
        return super().key_cancel()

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
            log_exception("MediaScreen.key_4", exc)
            return self.model

    def key_green(self) -> Any:
        """GREEN: تدوير التبويب Live → Movies → Series (تحميل كسول)."""
        try:
            index = (_TABS.index(self.active_tab) + 1) % len(_TABS)
            self.set_tab(_TABS[index])
            return self.model
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_green", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_yellow(self) -> Any:
        """YELLOW: تدوير فلتر التصنيف."""
        try:
            return self.cycle_category()
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_yellow", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_blue(self) -> Any:
        """BLUE: ترجمة للعنصر الحالي (يُمرَّر عنوانه)."""
        try:
            current = self.current_item()
            title = current.name if current else self.title_text
            try:
                from .subtitles_screen import SubtitlesScreen
            except ImportError:  # pragma: no cover
                from ui.subtitles_screen import SubtitlesScreen  # type: ignore
            if self._session_can_open():
                return self._session_open(SubtitlesScreen, media_title=title,
                                          data_dir=self.data_dir, storage=self.storage)
            return SubtitlesScreen(session=None, media_title=title,
                                   data_dir=self.data_dir, storage=self.storage)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_blue", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_menu(self) -> Any:
        try:
            if self._session_can_open():
                try:
                    from .settings_screen import SettingsScreen
                except ImportError:  # pragma: no cover
                    from ui.settings_screen import SettingsScreen  # type: ignore
                return self._session_open(SettingsScreen, data_dir=self.data_dir)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        """INFO: معلومات القناة ورابطها على شاشة المستخدم نفسه."""
        try:
            current = self.current_item()
            if current is None:
                text = self.error or "لا عنصر محدد"
            else:
                lines = [current.name, "النوع: %s" % current.kind.value]
                group = current.group or current.category_name
                if group:
                    lines.append("التصنيف: %s" % group)
                if current.year:
                    lines.append("السنة: %s" % current.year)
                if current.rating:
                    lines.append("التقييم: %s" % current.rating)
                if current.season is not None or current.episode is not None:
                    lines.append("الموسم: %s  الحلقة: %s" % (current.season, current.episode))
                if getattr(current, "number", None):
                    lines.append("الرقم: %s" % current.number)
                link = current.stream_url or getattr(
                    current, "cmd", None) or ""
                if link:
                    lines.append("الرابط: %s" % link)
                if current.description:
                    lines.append(current.description)
                text = "\n".join(lines)
            self.last_info = text
            self.show_message("تفاصيل", text)
            self.refresh()
            return text
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_info", exc, show_message=True, session=getattr(self, "session", None))
            return None


class _LocalCategory:
    """تصنيف محلي (مجموعة M3U) بواجهة Category نفسها."""

    def __init__(self, name: str) -> None:
        self.id = name
        self.name = name


def _call_factory(factory: Callable[..., Any], source: Any) -> Any:
    """`provider_factory(source)` أو بلا وسائط (للحقن في الاختبارات)."""
    try:
        params = [p for p in inspect.signature(factory).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)]
    except (TypeError, ValueError):
        params = [True]
    return factory(source) if params else factory()


def _extract_url(text: Any) -> str:
    """استخراج رابط من نتيجة create_link (قد تسبقه أداة مثل ffmpeg)."""
    value = str(text or "").strip()
    match = _URL_IN_TEXT_RE.search(value)
    return match.group(0) if match else value


def _m3u_items_for_source(source: Any) -> List[MediaItem]:
    """جلب عناصر M3U (يُستدعى في خيط الخلفية فقط)."""
    try:
        from ..m3u_auto import M3UAutoUpdater
    except ImportError:  # pragma: no cover
        from m3u_auto import M3UAutoUpdater  # type: ignore
    url = getattr(source, "url", "") or ""
    if not url:
        raise ValueError("مصدر M3U بلا رابط")
    if url.startswith("file://") or url.startswith("/"):
        # MediaItem مستورد أصلاً أعلى الملف من providers.media.
        # لا تستورده من models: ذلك يفشل على Enigma2 ويسقط إلى
        # `from m3u_parser import ...` الذي لا يعمل إلا في الاختبارات.
        try:
            from ..m3u_parser import parse_m3u_file
        except ImportError:  # pragma: no cover
            from m3u_parser import parse_m3u_file  # type: ignore
        playlist = parse_m3u_file(url[7:] if url.startswith("file://") else url)
        return [MediaItem(id=str(i), name=e.name, kind=MediaKind.LIVE,
                          stream_url=e.url,
                          group=getattr(e, "group", "") or "",
                          category_name=getattr(e, "group", "") or "",
                          logo=getattr(e, "logo", "") or "",
                          tvg_id=getattr(e, "tvg_id", None),
                          number=getattr(e, "channel_number", None),
                          headers=dict(getattr(e, "headers", {}) or {}))
                for i, e in enumerate(getattr(playlist, "entries", []) or [])]
    extra = getattr(source, "extra", None) or {}
    cache_path = extra.get("cache_path") if isinstance(extra, dict) else None
    updater = M3UAutoUpdater(source_url=url, cache_path=cache_path)
    return list(updater.items())


__all__ = ["MediaScreen"]
