# -*- coding: utf-8 -*-
"""
شاشة أساس آمنة (ui.base_screen).

ترث من `Screens.Screen.Screen` عند توفر Enigma2، وإلا تستخدم `object`،
ولا تُكسر أثناء الاختبار خارج Enigma2. منطق البيانات منفصل (`model`).
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

try:  # package
    from .crash_logger import append_log, log_exception
    from ..redact import redact_text
except ImportError:  # pragma: no cover
    from crash_logger import append_log, log_exception  # type: ignore
    from redact import redact_text  # type: ignore

# ---------------------------------------------------------------------------
# توافق Enigma2
# ---------------------------------------------------------------------------
ENIGMA2_AVAILABLE = False
try:  # Enigma2
    from Screens.Screen import Screen  # type: ignore
    ENIGMA2_AVAILABLE = True
except Exception:  # noqa: BLE001
    Screen = object  # type: ignore


# ---------------------------------------------------------------------------
# اعتراض مباشر لأكواد المفاتيح الخام عبر eActionMap
# ---------------------------------------------------------------------------
# على الجهاز (1.2.1) لم تعمل up/down رغم ActionMap وفهرس التحديد
# الخاص، والنص باهت كأن القائمة غير مركّزة. الاعتراض الخام بأولوية
# سالبة عالية يصل قبل خرائط الجهاز/InfoBar مهما كان السياق، وإعادة
# 1 (handled) تمنع وصول الضغطة لأي خريطة أخرى. يُفك الربط عند
# execEnd/doClose ويُعاد عند execBegin حتى لا تُحجب أزرار النظام
# ولا تصل الضغطة لشاشة خلفية.
KEY_UP = 103
KEY_LEFT = 105
KEY_RIGHT = 106
KEY_DOWN = 108
KEY_CHANNELUP = 402
KEY_CHANNELDOWN = 403
RAW_KEY_PRIO = -10000
# منع ازدواج: نفس الضغطة قد تصل خاماً وعبر ActionMap؛ نافذة قصيرة
# لكل اتجاه تكفي لأن المسارين يصلان في نفس اللحظة تقريباً، بينما
# ضغطة ريموت جديدة تمر خاماً مجدداً فتحدّث النافذة.
RAW_DEDUPE_SECONDS = 0.35


def bind_raw_keys(callback: Callable[..., Any]) -> bool:
    """ربط callback(key, flag) في eActionMap الحقيقي؛ False عند غيابه."""
    try:
        from enigma import eActionMap  # type: ignore
        eActionMap.getInstance().bindAction("", RAW_KEY_PRIO, callback)
        return True
    except Exception as exc:  # noqa: BLE001 - ActionMap يبقى مساراً احتياطياً
        if ENIGMA2_AVAILABLE:
            log_exception("bind_raw_keys", exc)
        return False


def unbind_raw_keys(callback: Callable[..., Any]) -> bool:
    """فك ربط callback نفسه حتى لا يحجب أزرار النظام بعد الخروج."""
    try:
        from enigma import eActionMap  # type: ignore
        eActionMap.getInstance().unbindAction("", callback)
        return True
    except Exception as exc:  # noqa: BLE001
        if ENIGMA2_AVAILABLE:
            log_exception("unbind_raw_keys", exc)
        return False


def _try(fn, *a, **k):
    """لا يُبتلع أي خطأ صامتاً؛ يُسجّل traceback ويُعاد None."""
    try:
        return fn(*a, **k)
    except Exception as exc:  # noqa: BLE001
        name = getattr(fn, "__name__", repr(fn))
        log_exception("_try:%s" % name, exc)
        return None


# ---------------------------------------------------------------------------
# سجلّ خدمة بدأتها الإضافة (لإيقافها/استعادة السابقة عند الخروج النهائي)
# ---------------------------------------------------------------------------
_PLAYBACK_STATE: Dict[str, Any] = {
    "active": False, "managed_by_movieplayer": False,
    "previous_ref": None, "current_ref": None, "session": None,
}


def _ref_key(ref: Any) -> str:
    if ref is None:
        return ""
    for attr in ("toString", "getPath"):
        fn = getattr(ref, attr, None)
        if callable(fn):
            try:
                return str(fn())
            except Exception:  # noqa: BLE001 - جرّب الطريقة التالية
                continue
    return str(ref)


def note_playback_started(session: Any, previous_ref: Any, current_ref: Any,
                          *, managed_by_movieplayer: bool) -> None:
    _PLAYBACK_STATE.update({
        "active": True, "managed_by_movieplayer": bool(managed_by_movieplayer),
        "previous_ref": previous_ref, "current_ref": current_ref, "session": session,
    })


def note_playback_stopped() -> None:
    _PLAYBACK_STATE.update({
        "active": False, "managed_by_movieplayer": False,
        "previous_ref": None, "current_ref": None, "session": None,
    })


def playback_state() -> Dict[str, Any]:
    return dict(_PLAYBACK_STATE)


def stop_unmanaged_playback(session: Any = None) -> bool:
    """إيقاف خدمة بدأتها الإضافة بلا MoviePlayer واستعادة الخدمة السابقة.

    إن كان MoviePlayer يدير التشغيل لا نلمس شيئاً؛ إغلاقه القياسي يستعيد
    الخدمة السابقة ويرجع لقائمة القنوات.
    """
    if not _PLAYBACK_STATE.get("active") or _PLAYBACK_STATE.get("managed_by_movieplayer"):
        return False
    sess = session or _PLAYBACK_STATE.get("session")
    nav = getattr(sess, "nav", None) if sess is not None else None
    previous = _PLAYBACK_STATE.get("previous_ref")
    current = _PLAYBACK_STATE.get("current_ref")
    note_playback_stopped()
    if nav is None:
        return False
    try:
        now = None
        getter = getattr(nav, "getCurrentlyPlayingServiceReference", None)
        if callable(getter):
            now = getter()
        # لا نوقف خدمة لم نبدأها (غيّرها المستخدم/النظام بعدنا)
        if now is not None and current is not None and _ref_key(now) != _ref_key(current):
            return False
        if previous is not None:
            if now is None or _ref_key(now) != _ref_key(previous):
                nav.playService(previous)
        elif callable(getattr(nav, "stopService", None)):
            nav.stopService()
        return True
    except Exception as exc:  # noqa: BLE001
        log_exception("stop_unmanaged_playback", exc)
        return False


class SafeScreen(Screen):  # type: ignore[misc,valid-type]
    """شاشة Enigma2 آمنة؛ تعمل كـ object خارج Enigma2."""

    skin_xml: Optional[str] = None
    skin_name: Optional[str] = None

    def __init__(self, session: Any = None, *args: Any, **kwargs: Any) -> None:
        self.session = session
        self.title_text = kwargs.pop("title", "")
        self._list_rows: List[Any] = []
        # فهرس تحديد خاص بنا: على الجهاز قد لا يتحرك تحديد MenuList
        # الداخلي (up/down بلا أثر وgetCurrentIndex يعيد 0)، فيبقى
        # المؤشر على العنصر الأول وحده القابل للدخول. لا نعتمد عليه.
        self._selected_index = 0
        self._shortcut_focus = None  # تركيز صف الاختصارات إن فُعّل
        self.model: Dict[str, Any] = {}
        self._background_threads: List[threading.Thread] = []
        self._ui_timers: List[Any] = []
        self._timer_callbacks: List[Tuple[Any, Callable[[], None]]] = []
        # قائمة تسليم لخيط الواجهة: (وقت الاستحقاق monotonic, callback)
        self._ui_queue: List[Tuple[float, Callable[[], None]]] = []
        self._ui_queue_lock = threading.Lock()
        self._draining_ui_queue = False
        self._poll_timer: Any = None
        self._closed = False
        self._closing = False
        self._raw_bound = False
        self._last_raw_direction: Optional[Tuple[str, float]] = None
        self._raw_key_callback = self._on_raw_key
        self._background_generation = 0
        self.last_message: str = ""
        self._enigma = ENIGMA2_AVAILABLE and session is not None
        if ENIGMA2_AVAILABLE:
            try:
                super().__init__(session)  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001
                log_exception("SafeScreen.Screen.__init__:%s" % self.__class__.__name__, exc)
                self._enigma = False
                raise
        _install_action_map(self)
        self._apply_skin()
        # مؤقّت polling يُنشأ هنا على خيط الواجهة (إنشاء الشاشة) ليفرّغ
        # قائمة التسليم إن فشل ربط مؤقّت تسليم لاحق من خيط خلفية.
        self._start_poll_timer()
        # تركيز القائمة صراحة + اعتراض خام للاتجاهات (execEnd يفكّه
        # عند فتح شاشة ابن، وexecBegin يعيده عند الرجوع)
        self._enable_list_selection()
        self._bind_raw_direction_keys()

    # ------------------------------------------------------------------
    def _apply_skin(self) -> None:
        if not ENIGMA2_AVAILABLE:
            return

        try:
            xml = self.load_skin_xml()
            if not xml:
                return

            cleaned = _clean_skin_xml(xml)
            if not cleaned:
                return

            class_name = self.__class__.__name__
            # اسم فريد لتجنّب تغلّب شاشة موجودة في `domScreens` على skin المضمّن
            skin_name = "MultiPortalPlayer_" + class_name
            self.skinName = skin_name  # type: ignore[attr-defined]
            self.skin = cleaned  # type: ignore[attr-defined]
            self.skin_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd") + os.sep  # type: ignore[attr-defined]
            self.skin = _ensure_components(self, cleaned)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            log_exception("_apply_skin:%s" % self.__class__.__name__, exc)
            # Skin failure مسجّل؛ لا نُخفي خطأ بصمت. screen guard في main سيعرض MessageBox.
            raise

    def load_skin_xml(self) -> Optional[str]:
        """قراءة ملف XML الخاص بالشاشة إن وُجد."""
        if self.skin_xml:
            return self.skin_xml
        name = self.skin_name
        if not name:
            return None
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd", name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                xml = fh.read()
            try:  # تطبيق السمة اللونية المختارة
                try:
                    from ..app_settings import apply_theme
                    from ..storage import get_writable_data_dir
                except ImportError:
                    from app_settings import apply_theme  # type: ignore
                    from storage import get_writable_data_dir  # type: ignore
                try:
                    from ..i18n import translate_text as _tt
                    from ..app_settings import load_settings as _ls
                except ImportError:
                    from i18n import translate_text as _tt  # type: ignore
                    from app_settings import load_settings as _ls  # type: ignore
                xml = _tt(xml, _ls(getattr(self, "data_dir", None)
                                   or get_writable_data_dir())["language"])
                xml = apply_theme(xml, getattr(self, "data_dir", None)
                                  or get_writable_data_dir())
                try:
                    from ..app_settings import load_settings
                except ImportError:
                    from app_settings import load_settings  # type: ignore
                _settings = load_settings(getattr(self, "data_dir", None)
                                          or get_writable_data_dir())
                _fs = int(_settings.get("font_size", 40))
                if _fs != 40:
                    xml = xml.replace("Regular;36", "Regular;%d" % _fs)
                    xml = xml.replace("Regular;38", "Regular;%d" % (_fs + 2))
                # عدد صفوف مخصص لكل صفحة: ارتفاع الصف والخط يتأقلمان
                # حتى تظهر الصفوف كلها ولا يُقصّ المؤشر أسفل القائمة.
                _rows_key = {"PortalScreen": "rows_accounts",
                             "MediaScreen": "rows_channels",
                             "SettingsScreen": "rows_settings"}.get(
                                 self.__class__.__name__)
                if _rows_key:
                    import re as _re
                    _rows = max(4, int(_settings.get(_rows_key) or 8))

                    def _fit_list(match):
                        tag = match.group(0)
                        size = _re.search(r'size="(\d+),(\d+)"', tag)
                        if not size:
                            return tag
                        height = int(size.group(2))
                        item_h = max(36, height // _rows)
                        if self.__class__.__name__ == "SettingsScreen":
                            # خط إعدادات أكبر بوضوح دون قصّ الصف
                            font = max(24, min(_fs + 10,
                                               int(item_h * 0.78)))
                        else:
                            font = max(20, min(_fs + 2,
                                               int(item_h * 0.62)))
                        tag = _re.sub(r'font="Regular;\d+"',
                                      'font="Regular;%d"' % font, tag)
                        tag = _re.sub(r'itemHeight="\d+"',
                                      'itemHeight="%d"' % item_h, tag)
                        return tag

                    xml = _re.sub(r'<widget name="list"[^>]*>', _fit_list, xml,
                                  count=1)
                    if self.__class__.__name__ == "MediaScreen":
                        _grows = max(4, int(_settings.get("rows_groups") or 8))
                        _gfont = max(20, min(_fs, int(560 / _grows * 0.62)))

                        def _fit_groups(match):
                            return _re.sub(r'font="Regular;\d+"',
                                           'font="Regular;%d"' % _gfont,
                                           match.group(0))

                        xml = _re.sub(r'<widget name="groups"[^>]*>',
                                      _fit_groups, xml, count=1)
            except Exception as theme_exc:  # noqa: BLE001
                log_exception('apply_theme', theme_exc)
            return xml
        except Exception as exc:  # noqa: BLE001
            log_exception("load_skin_xml:%s" % name, exc)
            return None

    # ------------------------------------------------------------------
    @property
    def is_closed(self) -> bool:
        return bool(getattr(self, "_closed", False) or getattr(self, "_closing", False))

    # ------------------------------------------------------------------
    # تسليم آمن لخيط الواجهة (queue + polling timer)
    # ------------------------------------------------------------------
    def _start_poll_timer(self) -> None:
        if not ENIGMA2_AVAILABLE or self._poll_timer is not None:
            return
        try:
            from enigma import eTimer  # type: ignore
            timer = eTimer()
            if not _connect_timer(timer, self.drain_ui_queue):
                log_exception("SafeScreen poll timer connect",
                              RuntimeError("eTimer has no usable callback API"))
                return
            _register_timer(self, timer, self.drain_ui_queue)
            self._poll_timer = timer
            try:
                timer.start(100, False)
            except TypeError:
                timer.start(100)
        except Exception as exc:  # noqa: BLE001 - القائمة تُفرَّغ عند المفاتيح
            log_exception("SafeScreen poll timer", exc)
            self._poll_timer = None

    def enqueue_ui(self, fn: Callable[[], None], delay_ms: float = 0) -> None:
        """وضع callback في قائمة خيط الواجهة (آمن من أي خيط)."""
        if _screen_gone(self):
            return
        due = time.monotonic() + max(0.0, float(delay_ms)) / 1000.0
        with self._ui_queue_lock:
            self._ui_queue.append((due, fn))

    def drain_ui_queue(self) -> None:
        """تنفيذ callbacks المستحقة؛ يُستدعى على خيط الواجهة فقط."""
        if _screen_gone(self) or getattr(self, "_draining_ui_queue", False):
            return
        self._draining_ui_queue = True
        try:
            while not _screen_gone(self):
                now = time.monotonic()
                with self._ui_queue_lock:
                    due = [entry for entry in self._ui_queue if entry[0] <= now]
                    if not due:
                        return
                    self._ui_queue = [e for e in self._ui_queue if e[0] > now]
                for _due, fn in due:
                    if _screen_gone(self):
                        return
                    try:
                        fn()
                    except Exception as exc:  # noqa: BLE001
                        log_exception("drain_ui_queue:%s" % self.__class__.__name__, exc)
        finally:
            self._draining_ui_queue = False

    def set_title(self, title: str) -> None:
        self.title_text = title
        if ENIGMA2_AVAILABLE and not self.is_closed:
            _try(self.setTitle, title)  # type: ignore[attr-defined]

    def set_items(self, items: List[Any]) -> None:
        if _screen_gone(self):
            return None  # لا رسم بعد الإغلاق (callback متأخر)
        try:
            # Cache: نفس قائمة الصفوف (قائمة كبيرة) لا تُعاد صياغتها/رسمها
            if items is getattr(self, "_last_items_source", None) and getattr(self, "_last_rendered", None) is not None:
                SafeScreen._clamp_selected_index(self)
                SafeScreen._sync_visual_selection(self)
                return None
            self._list_rows = items if hasattr(items, '__getitem__') else list(items)
            SafeScreen._clamp_selected_index(self)
            # MenuList/eListboxPythonStringContent يتوقع قائمة tuples؛
            # تمرير strings خام قد ينهار في طبقة C++ على بعض الصور.
            rendered = SafeScreen._window_rendered(self)
            self._marker_index = int(getattr(self, '_selected_index', 0) or 0)
            self._last_items_source = items
            self._last_rendered = rendered
            if ENIGMA2_AVAILABLE:
                try:
                    lst = self["list"]  # type: ignore[index]
                except Exception as exc:  # noqa: BLE001
                    log_exception("set_items list component", exc)
                    lst = None
                if lst is not None:
                    set_list = getattr(lst, "setList", None)
                    instance = getattr(lst, "instance", None)
                    instance_set_list = getattr(instance, "setList", None) if instance is not None else None
                    if callable(set_list):
                        _try(set_list, rendered)          # MenuList.setList(...)
                    elif callable(instance_set_list):
                        _try(instance_set_list, rendered) # instance.setList(...) إن وُجد
                    else:  # توافق مباشر خارج MenuList
                        _try(setattr, lst, "list", rendered)
                        invalidate = getattr(lst, "invalidate", None)
                        if callable(invalidate):          # `MenuList` لا يملك invalidate؛ لا استدعاء غير آمن
                            _try(invalidate)
                # setList يعيد التحديد البصري للأول على الجهاز؛ أعده لفهرسنا
                SafeScreen._sync_visual_selection(self)
        except Exception as exc:  # noqa: BLE001
            log_exception("set_items", exc)
            # لا ندع خطأ list إسقاط enigma2؛ `_try` يحمي الاستدعاءات الداخلية
            return None


    # ------------------------------------------------------------------
    # فهرس التحديد الخاص (لا يعتمد على تحديد MenuList الداخلي)
    # ------------------------------------------------------------------
    @property
    def selected_index(self) -> int:
        return int(getattr(self, "_selected_index", 0) or 0)

    def _clamp_selected_index(self) -> int:
        rows = getattr(self, "_list_rows", []) or []
        index = int(getattr(self, "_selected_index", 0) or 0)
        index = max(0, min(index, len(rows) - 1)) if rows else 0
        self._selected_index = index
        return index

    def select_index(self, index: int) -> int:
        """تعيين فهرس التحديد مع تنقل دائري: بعد الأخير يأتي الأول والعكس."""
        rows = getattr(self, "_list_rows", []) or []
        index = int(index or 0)
        self._selected_index = index % len(rows) if rows else 0
        self._sync_visual_selection()
        return self._selected_index

    def reset_selection(self) -> None:
        """إعادة المؤشر للأول عمداً (تبويب/تصنيف/حلقات/بحث جديد)."""
        self._selected_index = 0
        self._sync_visual_selection()

    def _row_tuple(self, index: int, item: Any) -> Any:
        """صف قائمة مع علامة تحديد مرسومة منا.

        على جهاز المستخدم (OpenATV 8.1) تأكد بالاختبار عن بُعد أن
        فهرسنا يتحرك (0->1 في السجل) بينما شريط تحديد MenuList لا
        يتحرك إطلاقاً رغم moveToIndex بلا أخطاء، وألوان السكين
        تتجاوز ألواننا. لذا نرسم العلامة داخل النص نفسه: الصف
        المحدد يبدأ بـ ">> " وغيره بمسافتين، فتظهر الحركة دائماً.
        """
        marker = ">> " if index == int(getattr(self, "_selected_index", 0) or 0) else "   "
        text = _item_text(item)
        try:
            from ..i18n import translate_text as _tt
            from ..app_settings import load_settings as _ls
        except ImportError:
            from i18n import translate_text as _tt  # type: ignore
            from app_settings import load_settings as _ls  # type: ignore
        text = _tt(text, _ls(getattr(self, "data_dir", "") or "")["language"])
        return (marker + text,)

    PAGE_SIZE = 9

    def _window_rendered(self):
        """صفوف الصفحة الحالية فقط (9) حتى يبقى المحدد داخل الشاشة."""
        rows = getattr(self, "_list_rows", []) or []
        index = int(getattr(self, "_selected_index", 0) or 0)
        page = SafeScreen.PAGE_SIZE
        try:
            try:
                from ..app_settings import load_settings
                from ..storage import get_writable_data_dir
            except ImportError:
                from app_settings import load_settings  # type: ignore
                from storage import get_writable_data_dir  # type: ignore
            _settings = load_settings(getattr(self, "data_dir", None)
                                      or get_writable_data_dir())
            _rows_key = {"PortalScreen": "rows_accounts",
                         "MediaScreen": "rows_channels",
                         "SettingsScreen": "rows_settings"}.get(
                             self.__class__.__name__, "page_size")
            page = int(_settings.get(_rows_key) or 8)
        except Exception as page_exc:  # noqa: BLE001
            log_exception('page_size', page_exc)
        start = (index // page) * page if rows else 0
        self._window_start = start
        return [SafeScreen._row_tuple(self, i, rows[i])
                for i in range(start, min(start + page, len(rows)))]

    def _refresh_marker(self) -> None:
        """إعادة رسم الصفحة عند تغيّر الفهرس حتى تتحرك العلامة وتصعد القائمة."""
        rows = getattr(self, "_list_rows", []) or []
        if not rows or getattr(self, "_marker_index", None) == int(getattr(self, '_selected_index', 0) or 0):
            return
        rendered = SafeScreen._window_rendered(self)
        self._last_rendered = rendered
        self._marker_index = int(getattr(self, '_selected_index', 0) or 0)
        try:
            lst = self["list"]  # type: ignore[index]
        except Exception:  # noqa: BLE001
            return
        set_list = getattr(lst, "setList", None)
        if callable(set_list):
            _try(set_list, rendered)

    def _sync_visual_selection(self) -> None:
        """نقل التحديد البصري لفهرسنا: علامة نصية + كل طرق MenuList."""
        if _screen_gone(self):
            return
        SafeScreen._refresh_marker(self)
        if not ENIGMA2_AVAILABLE:
            return
        SafeScreen._enable_list_selection(self)
        try:
            lst = self["list"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا قائمة في هذا السكين
            return
        index = int(getattr(self, '_selected_index', 0) or 0)
        # جرّب كل الطرق ولا تتوقف عند أولها: على الجهاز moveToIndex
        # موجود ولا يرمي خطأ لكنه لا يحرّك الشريط، فقد تنفع طريقة أخرى.
        for target in (lst, getattr(lst, "instance", None)):
            for name in ("moveToIndex", "setCurrentIndex", "moveSelectionTo"):
                fn = getattr(target, name, None) if target is not None else None
                if callable(fn):
                    try:
                        fn(index)
                    except Exception as exc:  # noqa: BLE001
                        log_exception("SafeScreen sync selection %s" % name, exc)

    def _enable_list_selection(self) -> None:
        """تفعيل تحديد MenuList صراحة؛ بدونه يظهر النص باهتاً بلا مؤشر.

        ملاحظة المستخدم على الجهاز: كتابة القائمة باهتة كأن المؤشر لم
        يدخل الإطار. eListbox يحتاج setSelectionEnable(True) على
        الـinstance، وبعض MenuList يعرضها على المكوّن نفسه؛ نجرّب
        الاثنين بحماية.
        """
        if not ENIGMA2_AVAILABLE or _screen_gone(self):
            return
        try:
            lst = self["list"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا قائمة في هذا السكين
            return
        for target in (lst, getattr(lst, "instance", None)):
            fn = getattr(target, "setSelectionEnable", None) if target is not None else None
            if callable(fn):
                try:
                    fn(False)  # إخفاء الشريط الأزرق الثابت؛ >> هي المؤشر
                except Exception as exc:  # noqa: BLE001
                    log_exception("SafeScreen setSelectionEnable", exc)

    # ------------------------------------------------------------------
    # اعتراض خام للاتجاهات (قبل خرائط الجهاز)
    # ------------------------------------------------------------------
    def _bind_raw_direction_keys(self) -> None:
        if not ENIGMA2_AVAILABLE or getattr(self, "_raw_bound", False):
            return
        if getattr(self, "_closed", False):
            return
        if bind_raw_keys(self._raw_key_callback):
            self._raw_bound = True

    def _unbind_raw_direction_keys(self) -> None:
        if not getattr(self, "_raw_bound", False):
            return
        self._raw_bound = False
        unbind_raw_keys(self._raw_key_callback)

    def _raw_direction_recent(self, direction: str) -> bool:
        last = getattr(self, "_last_raw_direction", None)
        return bool(last and last[0] == direction
                    and time.monotonic() - last[1] < RAW_DEDUPE_SECONDS)

    def _on_raw_key(self, key: Any, flag: Any = 0, *args: Any) -> int:
        """callback eActionMap: 1=handled يمنع وصول الضغطة للجهاز."""
        if key == 352:  # OK: ضغط مطوّل يفتح القائمة المنسدلة
            if flag == 0:
                self._ok_press_at = time.monotonic()
                return 0
            if flag == 2 and time.monotonic() - getattr(self, "_ok_press_at", 0) > 0.7 \
                    and not getattr(self, "_long_ok_done", False):
                self._long_ok_done = True
                handler = getattr(self, "key_9", None)
                if callable(handler):
                    try:
                        handler()
                    except Exception as exc:  # noqa: BLE001
                        log_exception("long OK context menu", exc)
                return 1
            if flag == 1:
                self._long_ok_done = False
            return 0
        direction = {KEY_UP: "up", KEY_DOWN: "down",
                     KEY_LEFT: "left", KEY_RIGHT: "right"}.get(key)
        if direction is None:
            return 0  # ليس زرنا؛ اتركه للنظام
        if getattr(self, "_closed", False):
            self._unbind_raw_direction_keys()
            return 0
        if flag == 1:
            return 1  # break: ابتلعه بلا حركة
        if getattr(self, "_closing", False):
            return 1  # إغلاق مؤجل: ابتلع حتى لا تصل للجهاز
        self._last_raw_direction = (direction, time.monotonic())
        try:
            self.drain_ui_queue()
            if not _screen_gone(self):
                self._key_direction(direction)
        except Exception as exc:  # noqa: BLE001 - لا إسقاط enigma2
            log_exception("SafeScreen raw key %s" % direction, exc)
        return 1

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # تنقّل الريموت على صف أزرار الاختصارات
    # ------------------------------------------------------------------
    def _has_shortcut_row(self) -> bool:
        return self.__class__.__name__ in ("PortalScreen", "MediaScreen")

    def _update_shortcut_focus(self) -> None:
        """إطار واضح حول زر الاختصار المحدد، ويختفي بلا تركيز."""
        if not ENIGMA2_AVAILABLE:
            return
        try:
            comp = self["shortcut_focus"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا مكوّن في هذا السكين
            return
        focus = getattr(self, "_shortcut_focus", None)
        try:
            instance = getattr(comp, "instance", None)
            if focus is None:
                for target in (instance, comp):
                    hide = getattr(target, "hide", None) if target else None
                    if callable(hide):
                        hide()
                        break
                return
            labels = ("1  مفضلة", "2  السجل", "3  ترتيب",
                      "8  بحث", "4  مساعدة", "0  تحديث")
            setter = getattr(comp, "setText", None)
            if callable(setter):
                setter(labels[int(focus)])
            row = getattr(self, "_shortcut_row", 0)
            if row == 0:
                ok_label = "OK فتح" if self.__class__.__name__ == "PortalScreen" else "OK تشغيل"
                labels = (ok_label, "7 المفضلة", "2 السجل", "6 مسح",
                          "8 بحث", "5 معلومات", "4 مساعدة", "0 تحديث")
                x, y, w = 36 + int(focus) * 232, 904, 228
            else:
                if self.__class__.__name__ == "PortalScreen":
                    labels = ("تعديل", "فحص", "استيراد", "ترجمة",
                              "1 تفضيل", "MENU إعدادات", "EXIT خروج")
                else:
                    labels = ("تعديل", "تبويب", "تصنيف", "ترجمة",
                              "1 تفضيل", "MENU إعدادات", "EXIT رجوع")
                xs = (36, 292, 548, 804, 1060, 1316, 1592)
                ws = (248, 248, 248, 248, 248, 268, 292)
                x, y, w = xs[int(focus)], 972, ws[int(focus)]
            setter = getattr(comp, "setText", None)
            if callable(setter):
                setter(labels[int(focus)])
            if instance is not None:
                from enigma import ePoint, eSize  # type: ignore
                instance.resize(eSize(w, 64))
                instance.move(ePoint(x, y))
                instance.show()
        except Exception as exc:  # noqa: BLE001
            log_exception("shortcut focus", exc)

    def _shortcut_activate(self) -> Any:
        """OK على زر اختصار محدد: تنفيذ مفتاحه الرقمي."""
        focus = getattr(self, "_shortcut_focus", None)
        if focus is None:
            return None
        self._shortcut_focus = None
        self._update_shortcut_focus()
        if getattr(self, "_shortcut_row", 0) == 1:
            names = ["key_red", "key_green", "key_yellow", "key_blue",
                     "key_1",
                     "key_menu", "key_cancel"]
            handler = getattr(self, names[int(focus)], None)
        else:
            if int(focus) == 0:
                handler = getattr(self, "key_ok", None)
            else:
                handler = getattr(self, "key_%d" % (1, 7, 2, 6, 8, 5, 4, 0)[int(focus)], None)
        if callable(handler):
            return handler()
        return None

    def _shortcut_direction(self, direction: str) -> bool:
        """معالجة الاتجاهات داخل صف الاختصارات؛ True إن استُهلكت."""
        if not self._has_shortcut_row():
            return False
        focus = getattr(self, "_shortcut_focus", None)
        rows = getattr(self, "_list_rows", []) or []
        if focus is None:
            if direction == "down" and rows:
                # الدخول من آخر صف ظاهر على الشاشة، لا آخر القائمة كلها
                try:
                    from ..app_settings import load_settings
                except ImportError:
                    from app_settings import load_settings  # type: ignore
                key = ("rows_accounts" if self.__class__.__name__ == "PortalScreen"
                       else "rows_channels")
                page = max(1, int(load_settings(
                    getattr(self, "data_dir", None)).get(key, 8)))
                start = (self.selected_index // page) * page
                last_visible = min(start + page, len(rows)) - 1
                if self.selected_index >= last_visible:
                    self._shortcut_return_index = self.selected_index
                    self._shortcut_row = 0
                    self._shortcut_focus = 0
                    self._update_shortcut_focus()
                    return True
            return False
        count = 8 if getattr(self, "_shortcut_row", 0) == 0 else 7
        if direction == "left":
            self._shortcut_focus = (int(focus) - 1) % count
        elif direction == "right":
            self._shortcut_focus = (int(focus) + 1) % count
        elif direction == "up":
            if getattr(self, "_shortcut_row", 0) == 1:
                self._shortcut_row = 0
                self._shortcut_focus = min(int(focus), 7)
            else:
                self._shortcut_focus = None
        elif direction == "down":
            if getattr(self, "_shortcut_row", 0) == 0:
                # الدخول إلى صف الأزرار الملونة
                self._shortcut_row = 1
                self._shortcut_focus = min(int(focus), 6)
            else:
                # إكمال القائمة من الصف التالي لمكان الدخول
                self._shortcut_focus = None
                self._shortcut_row = 0
                rows = getattr(self, "_list_rows", []) or []
                nxt = (getattr(self, "_shortcut_return_index", 0) + 1) % max(1, len(rows))
                self.select_index(nxt)
        else:
            return False
        self._update_shortcut_focus()
        return True

    def key_ok(self) -> Any:
        """OK؛ كل شاشة يمكنها إعادة تعريفه. handler حقيقي + حماية."""
        try:
            refresh = getattr(self, "refresh", None)
            if callable(refresh):
                return refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_ok:%s" % self.__class__.__name__, exc, show_message=True,
                          session=getattr(self, "session", None))
        return None

    def execBegin(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        """الشاشة أصبحت في المقدمة: أعد تفعيل الأزرار والمؤقّت.

        بعد رجوع شاشة ابن (مشغّل/قائمة) قد تكون الخريطة معطّلة من
        execEnd أو من محاولة إغلاق سابقة؛ بلا إعادة تفعيل تبقى الشاشة
        بلا أزرار ولا يمكن الخروج النهائي منها.
        """
        result = None
        super_exec = getattr(super(), "execBegin", None) if ENIGMA2_AVAILABLE else None
        if callable(super_exec):
            result = super_exec(*args)
        if not getattr(self, "_closed", False):
            # إغلاق مؤجل لم يكتمل؟ الشاشة عادت للمقدمة حية، فأعد فتحها
            self._closing = False
            self._enable_action_map()
            self._bind_raw_direction_keys()
            self._enable_list_selection()
            self._sync_visual_selection()
            self._update_shortcut_focus()
            self._start_poll_timer()
            self.drain_ui_queue()
        return result

    def execEnd(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        """الشاشة غادرت المقدمة؛ Enigma2 يعطّل خرائطها بنفسه.

        لا نعطّل الخريطة ولا نوقف مؤقّت polling يدوياً هنا: التسليم
        المعلّق (حلّ رابط zap مثلاً) يجب أن يصل، وexecBegin يعيد
        التفعيل عند الرجوع. الاعتراض الخام وحده يُفك هنا حتى لا تصل
        اتجاهات الشاشة الابن (مشغّل/حوار) لهذه الشاشة الخلفية.
        """
        self._unbind_raw_direction_keys()
        super_exec = getattr(super(), "execEnd", None) if ENIGMA2_AVAILABLE else None
        if callable(super_exec):
            return super_exec(*args)
        return None

    def _enable_action_map(self) -> None:
        try:
            actions = self["actions"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا ActionMap خارج Enigma2
            return
        set_enabled = getattr(actions, "setEnabled", None)
        if callable(set_enabled):
            try:
                set_enabled(True)
            except Exception as exc:  # noqa: BLE001
                log_exception("SafeScreen ActionMap enable", exc)

    def close(self, *retval: Any) -> Any:
        """طلب إغلاق: super().close() أولاً، والتنظيف في doClose.

        على OpenATV قد يؤجّل AnimationSetup تنفيذ doClose؛ تعطيل
        ActionMap وإيقاف المؤقّت قبل قبول الإغلاق يترك شاشة ظاهرة
        بلا أزرار (علامة X حمراء) ولا خروج نهائي. لذا لا تعطيل هنا:
        نعلّم _closing ونطلب الإغلاق، والتنظيف الفعلي في doClose.
        إن فشل الطلب تُعاد الأعلام والتفعيل حتى يمكن إعادة المحاولة.
        """
        if getattr(self, "_closed", False):
            return None
        if getattr(self, "_closing", False):
            # إغلاق مؤجل لم يكتمل بعد؛ لا طلب ثانٍ يربك الجلسة
            append_log("screen.close", "already closing %s" % self.__class__.__name__)
            return None
        self._closing = True
        try:
            if ENIGMA2_AVAILABLE:
                result = super().close(*retval)  # type: ignore[misc]
            else:
                result = self.doClose(*retval)
        except Exception:
            self._closing = False
            self._closed = False
            self._enable_action_map()
            self._bind_raw_direction_keys()
            self._start_poll_timer()
            raise
        append_log("screen.close", self.__class__.__name__)
        return result

    def doClose(self, *retval: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        """التنظيف الفعلي عند قبول الإغلاق، مرة واحدة، قبل حذف GUI."""
        if getattr(self, "_closed", False):
            return None
        self._closed = True
        self._closing = False
        self._background_generation = getattr(self, "_background_generation", 0) + 1
        with self._ui_queue_lock:
            self._ui_queue = []
        self._stop_ui_timers()
        self._poll_timer = None
        self._unbind_raw_direction_keys()
        self._disable_action_map()
        try:
            hook = getattr(self, "_on_close", None)
            if callable(hook):
                hook()
        except Exception as exc:  # noqa: BLE001 - خطاف الإغلاق لا يمنع الإغلاق
            log_exception("SafeScreen._on_close:%s" % self.__class__.__name__, exc)
        super_do_close = getattr(super(), "doClose", None) if ENIGMA2_AVAILABLE else None
        if callable(super_do_close):
            return super_do_close(*retval)
        return None

    def _stop_ui_timers(self) -> None:
        timers = list(getattr(self, "_ui_timers", []) or [])
        callbacks = list(getattr(self, "_timer_callbacks", []) or [])
        self._ui_timers = []
        self._timer_callbacks = []
        for timer, fn in callbacks:
            _disconnect_timer(timer, fn)
        for timer in timers:
            stop = getattr(timer, "stop", None)
            if callable(stop):
                try:
                    stop()
                except Exception as exc:  # noqa: BLE001
                    log_exception("SafeScreen timer stop", exc)

    def _disable_action_map(self) -> None:
        try:
            actions = self["actions"]  # type: ignore[index]
        except Exception:  # noqa: BLE001 - لا ActionMap خارج Enigma2
            return
        set_enabled = getattr(actions, "setEnabled", None)
        if callable(set_enabled):
            try:
                set_enabled(False)
            except Exception as exc:  # noqa: BLE001
                log_exception("SafeScreen ActionMap disable", exc)

    def key_cancel(self) -> Any:
        """EXIT/Cancel؛ إغلاق واحد نظيف، وفشله لا يعلّق الشاشة."""
        if getattr(self, "_closed", False) or getattr(self, "_closing", False):
            return None
        try:
            result = self.close()
            if not self._closed and not self._closing:
                # close مستبدَل/قديم لم يعلّم الحالة؛ امنع طلباً مكرراً
                self._closing = True
            return result
        except Exception as exc:  # noqa: BLE001
            self._closing = False
            self._closed = False
            log_exception("key_cancel:%s" % self.__class__.__name__, exc)
            return None

    def key_red(self) -> Any:
        try:
            handler = getattr(self, "handle_red", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_red:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_green(self) -> Any:
        try:
            handler = getattr(self, "handle_green", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_green:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_yellow(self) -> Any:
        try:
            handler = getattr(self, "handle_yellow", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_yellow:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_blue(self) -> Any:
        try:
            handler = getattr(self, "handle_blue", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_blue:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_menu(self) -> Any:
        try:
            handler = getattr(self, "handle_menu", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_menu:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_info(self) -> Any:
        try:
            handler = getattr(self, "handle_info", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_info:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_up(self) -> Any:
        return self._key_direction("up")

    def key_down(self) -> Any:
        return self._key_direction("down")

    def key_left(self) -> Any:
        return self._key_direction("left")

    def key_right(self) -> Any:
        return self._key_direction("right")

    def _key_direction(self, direction: str) -> Any:
        """تنقّل بفهرسنا الخاص؛ MenuList البصري يُزامَن ولا يُعتمد عليه.

        على الجهاز قد تكون up/down في MenuList بلا أثر فيبقى المؤشر
        على الأول. هنا up/down خطوة، وleft/right صفحة (10)، بلا التفاف.
        """
        try:
            if self._shortcut_direction(direction):
                return self.selected_index
            before = self.selected_index
            handler = getattr(self, "handle_" + direction, None)
            if callable(handler):
                result = handler()
                append_log("key.direction", "%s %s index %d->%d rows=%d" % (
                    self.__class__.__name__, direction, before,
                    self.selected_index, len(getattr(self, "_list_rows", []) or [])))
                return result
            rows = getattr(self, "_list_rows", []) or []
            if not rows:
                return None
            step = {"up": -1, "down": 1, "left": -10, "right": 10}.get(direction, 0)
            if not step:
                return None
            # محاولة تحريك MenuList نفسه أيضاً (قد يعمل على بعض الصور)،
            # ثم فرض فهرسنا بصرياً حتى لا يختلفا.
            try:
                lst = self["list"]  # type: ignore[index]
            except Exception:  # noqa: BLE001 - خارج Enigma2 لا مكوّن قائمة
                lst = None
            method = getattr(lst, direction, None) if lst is not None else None
            if not callable(method) and direction in ("left", "right"):
                method = getattr(lst, "pageUp" if direction == "left" else "pageDown", None) \
                    if lst is not None else None
            if callable(method):
                try:
                    method()
                except Exception as exc:  # noqa: BLE001 - فهرسنا هو المرجع
                    log_exception("_key_direction list %s" % direction, exc)
            result = self.select_index(self.selected_index + step)
            _changed = getattr(self, "_on_selection_changed", None)
            if callable(_changed):
                _try(_changed)
            append_log("key.direction", "%s %s index %d->%d rows=%d" % (
                self.__class__.__name__, direction, before, result, len(rows)))
            return result
        except Exception as exc:  # noqa: BLE001
            log_exception("key_%s:%s" % (direction, self.__class__.__name__), exc)
        return None

    def refresh(self) -> None:  # pragma: no cover - يُعاد تعريفه
        pass

    # ------------------------------------------------------------------
    # عمل في الخلفية + رسائل
    # ------------------------------------------------------------------
    def run_background(self, work: Callable[[], Any],
                       on_done: Callable[[Any, Optional[BaseException]], None],
                       executor: Any = None) -> Any:
        """تشغيل `work` بعيداً عن خيط الواجهة ثم `on_done(result, exc)`.

        `executor` قابل للحقن للاختبارات: دالة تأخذ job وتنفّذها (متزامنة
        مثلاً `lambda fn: fn()`) أو كائن له `submit`. الافتراضي خيط منفصل.
        عند توفر enigma يُسلَّم الإكمال عبر `eTimer` إلى خيط الواجهة،
        وإلا يُستدعى مباشرة.
        """
        return run_background(self, work, on_done, executor=executor)

    def join_background(self, timeout: Optional[float] = None) -> None:
        """انتظار خيوط الخلفية (للاختبارات/الإغلاق النظيف)."""
        for thread in list(self._background_threads):
            thread.join(timeout)
        self._background_threads = [t for t in self._background_threads if t.is_alive()]

    # اسم بديل واضح للاختبارات
    wait_idle = join_background

    def show_message(self, title: str, text: str) -> bool:
        """رسالة منقّحة للمستخدم؛ لا شيء يُعرض بعد إغلاق الشاشة."""
        if _screen_gone(self):
            return False
        self.last_message = redact_text("%s\n%s" % (title, text)) if title else redact_text(text)
        return show_message(getattr(self, "session", None), title, text)


def show_message(session: Any, title: str, text: str) -> bool:
    """عرض MessageBox منقّح إن توفرت جلسة Enigma2؛ يعيد هل عُرض فعلاً."""
    if session is None or not callable(getattr(session, "open", None)):
        return False
    try:
        from Screens.MessageBox import MessageBox
    except Exception as exc:  # noqa: BLE001
        log_exception("show_message MessageBox import", exc)
        return False
    body = redact_text("%s\n%s" % (title, text)) if title else redact_text(text)
    try:
        session.open(MessageBox, body[:1800], getattr(MessageBox, "TYPE_INFO", 1))
        return True
    except Exception as exc:  # noqa: BLE001
        log_exception("show_message MessageBox open", exc)
        return False


def _screen_gone(screen: Any) -> bool:
    return bool(getattr(screen, "_closed", False) or getattr(screen, "_closing", False))


def _connect_timer(timer: Any, fn: Callable[[], None]) -> bool:
    """ربط callback بمؤقّت Enigma2 بالـAPI الحقيقية.

    على OpenATV الحقيقي `eTimer` لا يملك `timeout.connect` إطلاقاً
    (AttributeError مؤكد من سجل الجهاز)؛ الـAPI هي `timer.callback`
    قائمة تُضاف إليها الدالة. الترتيب: callback list، ثم
    `timeout.get()` list، ثم `timeout.connect` ملاذاً أخيراً فقط إن
    وُجدت فعلاً.
    """
    callback = getattr(timer, "callback", None)
    append = getattr(callback, "append", None)
    if callable(append):
        try:
            append(fn)
            return True
        except Exception as exc:  # noqa: BLE001 - جرّب البديل التالي
            append_log("timer connect callback", repr(exc))
    timeout = getattr(timer, "timeout", None)
    getter = getattr(timeout, "get", None)
    if callable(getter):
        try:
            lst = getter()
            append = getattr(lst, "append", None)
            if callable(append):
                append(fn)
                return True
        except Exception as exc:  # noqa: BLE001 - جرّب البديل التالي
            append_log("timer connect timeout.get", repr(exc))
    connect = getattr(timeout, "connect", None)
    if callable(connect):
        try:
            connect(fn)
            return True
        except Exception as exc:  # noqa: BLE001
            append_log("timer connect timeout.connect", repr(exc))
    return False


def _disconnect_timer(timer: Any, fn: Callable[[], None]) -> None:
    """فصل callback من مؤقّت قبل إيقافه حتى لا يلمس شاشة ميتة.

    الفحص قبل الحذف: على الجهاز كان الحذف الأعمى يرمي ValueError
    ويملأ السجل ضجيجاً عند كل إغلاق شاشة.
    """
    lists = [getattr(timer, "callback", None)]
    timeout = getattr(timer, "timeout", None)
    getter = getattr(timeout, "get", None)
    if callable(getter):
        try:
            lists.append(getter())
        except Exception as exc:  # noqa: BLE001
            append_log("timer disconnect timeout.get", repr(exc))
    for lst in lists:
        remove = getattr(lst, "remove", None)
        if callable(remove) and isinstance(lst, list) and fn in lst:
            remove(fn)


def _register_timer(screen: Any, timer: Any, fn: Callable[[], None]) -> None:
    timers = getattr(screen, "_ui_timers", None)
    if isinstance(timers, list) and timer not in timers:
        timers.append(timer)  # منع جمع القمامة + إيقاف عند الإغلاق
    callbacks = getattr(screen, "_timer_callbacks", None)
    if isinstance(callbacks, list):
        callbacks.append((timer, fn))


def _unregister_timer(screen: Any, timer: Any) -> None:
    timers = getattr(screen, "_ui_timers", None)
    if isinstance(timers, list) and timer in timers:
        timers.remove(timer)
    callbacks = getattr(screen, "_timer_callbacks", None)
    if isinstance(callbacks, list):
        screen._timer_callbacks = [(t, f) for (t, f) in callbacks if t is not timer]


def _deliver_after(screen: Any, delay_ms: float,
                   deliver: Callable[[], None]) -> bool:
    """تسليم callback لخيط الواجهة بعد مهلة، بلا لمس UI من خيط عامل.

    عند توفر enigma لا يُسلَّم أبداً مباشرة من خيط الخلفية: مؤقّت
    single-shot، وإن فشل ربطه/إنشاؤه تُوضَع في قائمة الشاشة التي
    يفرّغها مؤقّت polling المنشأ على خيط الواجهة (أو معالج مفتاح تالٍ).
    يعيد False فقط خارج Enigma2 حيث التسليم المباشر آمن للاختبارات.
    """
    if _screen_gone(screen):
        return True  # مُهمل عمداً؛ لا مؤقّت جديد لشاشة ميتة
    if not ENIGMA2_AVAILABLE:
        return False
    try:
        from enigma import eTimer  # type: ignore
        timer = eTimer()

        def _fire() -> None:
            _unregister_timer(screen, timer)
            if not _screen_gone(screen):
                deliver()

        if not _connect_timer(timer, _fire):
            raise RuntimeError("eTimer has no usable callback API")
        _register_timer(screen, timer, _fire)
        try:
            timer.start(int(delay_ms), True)  # single-shot
        except TypeError:
            timer.start(int(delay_ms))
        return True
    except Exception as exc:  # noqa: BLE001
        log_exception("eTimer deliver (queued for UI thread)", exc)
        enqueue = getattr(screen, "enqueue_ui", None)
        if callable(enqueue):
            enqueue(deliver, delay_ms)
        return True  # لا تسليم مباشر من خيط الخلفية أبداً مع enigma


def _deliver_on_ui_thread(screen: Any, deliver: Callable[[], None]) -> bool:
    """تسليم callback إلى خيط واجهة Enigma2 فوراً (مهلة صفر)."""
    return _deliver_after(screen, 0, deliver)


def run_background(screen: Any, work: Callable[[], Any],
                   on_done: Callable[[Any, Optional[BaseException]], None],
                   executor: Any = None) -> Any:
    """تنفيذ `work` في الخلفية (لا على خيط الواجهة) ثم إشعار `on_done`.

    إن أُغلقت الشاشة أثناء العمل يُهمل الإشعار تماماً: لا refresh ولا
    MessageBox ولا لمس لمكوّنات شاشة ميتة (سبب تجميد عند الخروج).
    """
    generation = getattr(screen, "_background_generation", 0)

    def job() -> None:
        try:
            result, exc = work(), None
        except BaseException as err:  # noqa: BLE001 - يُسلَّم للشاشة لعرضه منقّحاً
            result, exc = None, err

        def deliver() -> None:
            if _screen_gone(screen) or getattr(screen, "_background_generation", 0) != generation:
                return
            try:
                on_done(result, exc)
            except Exception as done_exc:  # noqa: BLE001
                log_exception("run_background on_done:%s" % screen.__class__.__name__, done_exc,
                              show_message=not _screen_gone(screen),
                              session=getattr(screen, "session", None))

        if not _deliver_on_ui_thread(screen, deliver):
            deliver()

    if executor is not None:
        submit = getattr(executor, "submit", None)
        if callable(submit):
            return submit(job)
        return executor(job)
    thread = threading.Thread(target=job, daemon=True,
                              name="MultiPortalPlayer-%s" % screen.__class__.__name__)
    threads = getattr(screen, "_background_threads", None)
    if isinstance(threads, list):
        threads.append(thread)
    thread.start()
    return thread


def _dispatch_key(screen: Any, key: str) -> Any:
    """توجيه زر لمعالجه؛ بلا تسجيل لكل ضغطة، ولا شيء بعد الإغلاق."""
    if _screen_gone(screen):
        return None
    # معالج المفتاح يعمل على خيط الواجهة: فرّغ أي تسليم معلّق أولاً
    drain = getattr(screen, "drain_ui_queue", None)
    if callable(drain):
        drain()
    if _screen_gone(screen):
        return None
    # ازدواج المسارين: الضغطة نفسها وصلت خاماً قبل لحظة ونفّذت
    # الحركة؛ وصولها عبر ActionMap الآن يجب ألا يحرّك ثانية.
    recent = getattr(screen, "_raw_direction_recent", None)
    if key in ("up", "down", "left", "right") and callable(recent) and recent(key):
        return None
    handler = getattr(screen, "key_" + key, None)
    if not callable(handler):
        return None
    try:
        return handler()
    except Exception as exc:  # noqa: BLE001
        log_exception("ActionMap.%s:%s" % (key, screen.__class__.__name__), exc,
                      show_message=not _screen_gone(screen),
                      session=getattr(screen, "session", None))
        return None


def _install_action_map(screen: Any) -> None:
    """ActionMap قياسي OpenATV؛ أزرار مدعومة + safe handlers."""
    try:
        from Components.ActionMap import ActionMap
    except Exception as exc:  # noqa: BLE001
        if ENIGMA2_AVAILABLE:  # خارج Enigma2 غيابه متوقّع، لا ضجيج في السجل
            log_exception("ActionMap import", exc)
        return

    keys = ("ok", "cancel", "red", "green", "yellow", "blue", "up", "down", "left", "right", "menu", "info")
    actions = {key: (lambda key=key: _dispatch_key(screen, key)) for key in keys}
    # أفعال ListboxActions الحقيقية للتنقّل في القائمة
    actions["pageUp"] = lambda: _dispatch_key(screen, "left")
    actions["pageDown"] = lambda: _dispatch_key(screen, "right")
    for digit in "0123456789":
        actions[digit] = (lambda digit=digit: _dispatch_key(screen, digit))
    try:
        action_map = ActionMap(
            ["OkCancelActions", "DirectionActions", "ListboxActions",
             "ColorActions", "MenuActions", "InfoActions", "NumberActions"],
            actions,
            # أولوية سالبة حتى لا تسرق خرائط InfoBar/العامة up/down
            # من قائمتنا؛ تُعطَّل الخريطة عند الإغلاق فلا تحجب النظام.
            prio=-5,
        )
        screen["actions"] = action_map
    except Exception as exc:  # noqa: BLE001
        log_exception("ActionMap install:%s" % screen.__class__.__name__, exc)


def _clean_skin_xml(xml: str) -> str:
    """Enigma2 `fromstring` يرفض Unicode مع `<?xml encoding=...?>`؛ أزل التصريح فقط."""
    text = (xml or "").strip()
    if text.startswith("<?xml"):
        end = text.find("?>")
        if end != -1:
            text = text[end + 2 :].lstrip()
    return text


def _set_component_text(screen: Any, name: str, value: Any) -> None:
    """تعيين نص Label/StaticText/ScrollLabel إن وُجد، بحماية كاملة."""
    if not ENIGMA2_AVAILABLE or _screen_gone(screen):
        return
    try:
        component = screen[name]
    except Exception:  # noqa: BLE001 - مكوّن غير موجود في هذا السكين
        return
    try:
        from ..i18n import translate_text as _tt
        from ..app_settings import load_settings as _ls
    except ImportError:
        try:
            from i18n import translate_text as _tt  # type: ignore
            from app_settings import load_settings as _ls  # type: ignore
        except Exception as _exc:  # noqa: BLE001
            log_exception("i18n import", _exc)
            _tt = None
    if _tt is not None:
        try:
            value = _tt(value, _ls(getattr(screen, "data_dir", "") or "")["language"])
        except Exception as _exc:  # noqa: BLE001
            log_exception("i18n translate", _exc)
    try:
        setter = getattr(component, "setText", None)
        if callable(setter):
            setter(redact_text(value))
            return
        setter = getattr(component, "set_string", None)
        if callable(setter):
            setter(redact_text(value))
            return
        # ScrollLabel بعض الصور يستخدم setText؛ لا نفترض أي attribute آخر
    except Exception as exc:  # noqa: BLE001
        log_exception("_set_component_text set=%s" % name, exc)


def _item_text(item: Any) -> str:
    """سطر عرض نظيف: الاسم وشارات قصيرة فقط، بلا روابط مشوّشة."""
    if item is None:
        return ""
    if isinstance(item, str):
        return redact_text(item)
    if isinstance(item, (tuple, list)):
        return " - ".join(_item_text(x) for x in item if x not in (None, ""))
    if isinstance(item, dict):
        name = str(item.get("name") or item.get("title") or item.get("label") or "")
        kind = str(item.get("kind") or item.get("type") or item.get("source_type") or "")
        if kind.lower() in ("live", "movie", "series", "episode"):
            badges = []
            if item.get("is_favorite"):
                badges.append("★")
            if item.get("year"):
                badges.append("(%s)" % item["year"])
            if item.get("rating"):
                badges.append("★%.1f" % float(item["rating"]))
            if item.get("can_resume") and item.get("progress_percent"):
                badges.append("▶ %d%%" % int(item["progress_percent"]))
            group = item.get("group") or item.get("category")
            if group:
                badges.append("[%s]" % group)
            return redact_text("  ".join([name] + badges) if badges else name)
        if kind.lower() in ("setting", "action", "info", "error", "keys"):
            return redact_text(name)
        if kind:
            text = "%s   [%s]" % (name, kind)
            if item.get("expiry"):
                text += "   %s" % item["expiry"]
            if item.get("is_favorite"):
                text = "★ " + text
            return redact_text(text)
        return redact_text(name or item)
    return redact_text(item)


def _ensure_components(screen: Any, xml: str) -> str:
    """إنشاء components المطلوبة قبل `readSkin` حتى لا تظهر SkinError.

    أي widget تعذّر إنشاء مكوّنه يُحذف من XML المعاد بدل ترك السكين
    يشير لمكوّن غير موجود (SkinError قد يُسقط Enigma2 عند العرض).
    """
    try:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(xml)
    except Exception as exc:  # noqa: BLE001
        log_exception("_ensure_components XML parse", exc)
        return xml

    changed = False
    for widget in list(root.findall("widget")):
        name = widget.attrib.get("name")
        if not name or widget.attrib.get("source"):
            continue
        try:
            if name in screen:
                continue
        except Exception as exc:  # noqa: BLE001
            log_exception("_ensure_components check name=%r" % name, exc)

        component = None
        if name == "list":
            try:
                from Components.MenuList import MenuList

                component = MenuList([])
            except Exception as exc:  # noqa: BLE001
                log_exception("MenuList import/create name=%r" % name, exc)
        elif name == "cover":
            try:
                from Components.Pixmap import Pixmap

                component = Pixmap()
            except Exception as exc:  # noqa: BLE001
                log_exception("Pixmap import/create name=%r" % name, exc)
        if component is None:
            try:
                from Components.Label import Label

                component = Label("")
            except Exception as exc:  # noqa: BLE001
                log_exception("Label import/create name=%r" % name, exc)
        if component is not None:
            _try(screen.__setitem__, name, component)
        else:
            root.remove(widget)
            changed = True
    if changed:
        try:
            return ET.tostring(root, encoding="unicode")
        except Exception as exc:  # noqa: BLE001
            log_exception("_ensure_components serialize", exc)
    return xml


__all__ = ["SafeScreen", "ENIGMA2_AVAILABLE", "_set_component_text",
           "run_background", "show_message", "note_playback_started",
           "note_playback_stopped", "playback_state", "stop_unmanaged_playback",
           "_connect_timer", "_disconnect_timer", "_register_timer",
           "_unregister_timer", "_deliver_after", "_deliver_on_ui_thread"]
