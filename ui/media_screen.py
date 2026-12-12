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
_TAB_LABELS = {_TAB_LIVE: "Live", _TAB_MOVIES: "Movies", _TAB_SERIES: "Series"}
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


def _default_provider_factory(source: Any) -> Any:
    try:
        from ..providers import create_provider
    except ImportError:  # pragma: no cover
        from providers import create_provider  # type: ignore
    return create_provider(source)


def _source_type_name(source: Any) -> str:
    value = getattr(getattr(source, "type", None), "value", None)
    return str(value or getattr(source, "type", "") or "").lower()


class MediaScreen(SafeScreen):
    """شاشة محتوى موصولة بمزوّد (Xtream/Stalker) أو قائمة M3U محلية."""

    skin_name = SKIN_NAME

    def __init__(self, session: Any = None, *, items: Optional[List[MediaItem]] = None,
                 resume_manager: Optional[ResumeManager] = None, title: str = "MultiPortalPlayer",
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
            factory = self.provider_factory or _default_provider_factory
            self.provider = _call_factory(factory, self.media_source)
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
            fetch_items = getattr(provider, items_method, None)
            if not callable(fetch_items):
                raise ValueError("المزوّد لا يدعم تبويب %s" % _TAB_LABELS[tab])
            items = list(fetch_items(category_id) or [])
            for item in items:
                self._stamp_item(item)
            return {"items": items, "categories": categories}

        def on_done(result: Any, exc: Optional[BaseException]) -> None:
            if seq != self._load_seq or self.is_closed:
                return  # نتيجة قديمة أو شاشة مغلقة — تُهمل تماماً
            self.loading = False
            if exc is not None:
                self.error = redact_text(str(exc)) or exc.__class__.__name__
                self.status = "خطأ في التحميل"
                log_exception("MediaScreen.load_tab:%s" % tab, exc if isinstance(exc, Exception) else None)
            else:
                self.error = None
                self.status = ""
                if self._is_m3u():
                    self.all_items = list(result["items"])
                    for loaded in _TABS:
                        self._loaded_tabs.add(loaded)
                else:
                    self._tab_items[tab] = list(result["items"])
                    if result["categories"] or tab not in self._tab_categories:
                        self._tab_categories[tab] = list(result["categories"])
                    self._loaded_tabs.add(tab)
            self._invalidate_items_cache()
            self.refresh()

        self.run_background(work, on_done, executor=self.executor)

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
            return list(self._tab_categories.get(tab, []))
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

    def cycle_category(self) -> Dict[str, Any]:
        """YELLOW: تدوير فلتر التصنيف (الكل + تصنيفات المزوّد/مجموعات M3U)."""
        if self._episodes is not None:
            self.status = "التصنيف يُغيَّر من قائمة المسلسلات (EXIT للرجوع)"
            self.refresh()
            return self.model
        categories = self.categories_for()
        total = len(categories) + 1
        index = (self._category_index.get(self.active_tab, 0) + 1) % total
        self._category_index[self.active_tab] = index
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
            rows = [self._row(i) for i in vis]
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
            "name": item.name, "kind": item.kind.value, "id": item.id, "logo": item.logo,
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
        category = self.current_category()
        _set_component_text(self, "search", "التصنيف: %s" % (
            getattr(category, "name", "") if category else "الكل"))
        status = self.error or self.status or self.last_message
        _set_component_text(self, "status", status)
        return self.model

    # ------------------------------------------------------------------
    # العنصر الحالي / المفضلة
    # ------------------------------------------------------------------
    def current_item(self) -> Optional[MediaItem]:
        try:
            visible = self.visible_items()
            if not visible:
                return None
            index = 0
            if getattr(self, "_enigma", False):
                try:
                    get_index = getattr(self["list"], "getCurrentIndex", None)  # type: ignore[index]
                    if callable(get_index):
                        index = int(get_index())
                except Exception as exc:  # noqa: BLE001
                    log_exception("MediaScreen.current_item index", exc)
                    index = 0
            if 0 <= index < len(visible):
                return visible[index]
            return visible[0]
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
            if seq != self._load_seq or self.is_closed:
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
            if seq != self._load_seq or self.is_closed:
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
                open_with_callback(
                    self._on_movieplayer_closed, player_cls, ref,
                    playlist_items=list(self._playlist_snapshot),
                    playlist_index=self._playlist_index,
                    zap_resolver=self._zap_resolve_async,
                    on_index_changed=self._on_player_index_changed,
                    on_save_resume=self._save_resume_position)
                playback.extra["player"] = "channelplayer"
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
        """نقل تحديد MenuList فعلياً حتى يرجع المستخدم لنفس القناة."""
        if not getattr(self, "_enigma", False):
            return
        try:
            lst = self["list"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا قائمة في هذا السكين
            return
        for name in ("moveToIndex", "setCurrentIndex", "moveSelectionTo"):
            fn = getattr(lst, name, None)
            if callable(fn):
                try:
                    fn(int(index))
                    return
                except Exception as exc:  # noqa: BLE001 - جرّب التالي
                    log_exception("MediaScreen sync selection %s" % name, exc)
        instance = getattr(lst, "instance", None)
        fn = getattr(instance, "moveSelectionTo", None) if instance is not None else None
        if callable(fn):
            try:
                fn(int(index))
            except Exception as exc:  # noqa: BLE001
                log_exception("MediaScreen sync selection instance", exc)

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
            self._sync_list_selection(self._playlist_index)
            self.refresh()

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
        if self._fallback_playing:
            self._stop_fallback_playback()
            return self.model
        if self._episodes is not None:
            self._episodes = None
            self._episodes_series = None
            self.status = ""
            self._invalidate_items_cache()
            self.refresh()
            return self.model
        return super().key_cancel()

    def key_red(self) -> Any:
        """RED: مفضلة العنصر الحالي (إضافة/إزالة مع رسالة)."""
        try:
            current = self.current_item()
            if current is None:
                self.show_message("المفضلة", "لا عنصر محدد")
                self.refresh()
                return False
            return self.toggle_item_favorite(current)
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_red", exc, show_message=True, session=getattr(self, "session", None))
            return False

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
                    from .about_screen import AboutScreen
                except ImportError:  # pragma: no cover
                    from ui.about_screen import AboutScreen  # type: ignore
                return self._session_open(AboutScreen)
            return self.refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("MediaScreen.key_menu", exc, show_message=True, session=getattr(self, "session", None))
            return None

    def key_info(self) -> Any:
        """INFO: تفاصيل منقّحة (تسمية مضيف آمنة فقط، لا رابط كامل)."""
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
                label = safe_url_label(current.stream_url) or safe_url_label(
                    getattr(self.media_source, "url", ""))
                if label:
                    lines.append("الخادم: %s" % label)
                if current.description:
                    lines.append(redact_text(current.description))
                text = redact_text("\n".join(lines))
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
    extra = getattr(source, "extra", None) or {}
    cache_path = extra.get("cache_path") if isinstance(extra, dict) else None
    updater = M3UAutoUpdater(source_url=url, cache_path=cache_path)
    return list(updater.items())


__all__ = ["MediaScreen"]
