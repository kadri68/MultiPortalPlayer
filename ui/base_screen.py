# -*- coding: utf-8 -*-
"""
شاشة أساس آمنة (ui.base_screen).

ترث من `Screens.Screen.Screen` عند توفر Enigma2، وإلا تستخدم `object`،
ولا تُكسر أثناء الاختبار خارج Enigma2. منطق البيانات منفصل (`model`).
"""
from __future__ import annotations

import os
import threading
from typing import Any, Callable, Dict, List, Optional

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


def _try(fn, *a, **k):
    """لا يُبتلع أي خطأ صامتاً؛ يُسجّل traceback ويُعاد None."""
    try:
        return fn(*a, **k)
    except Exception as exc:  # noqa: BLE001
        name = getattr(fn, "__name__", repr(fn))
        log_exception("_try:%s" % name, exc)
        return None


class SafeScreen(Screen):  # type: ignore[misc,valid-type]
    """شاشة Enigma2 آمنة؛ تعمل كـ object خارج Enigma2."""

    skin_xml: Optional[str] = None
    skin_name: Optional[str] = None

    def __init__(self, session: Any = None, *args: Any, **kwargs: Any) -> None:
        self.session = session
        self.title_text = kwargs.pop("title", "")
        self.items: List[Any] = []
        self.model: Dict[str, Any] = {}
        self._background_threads: List[threading.Thread] = []
        self._ui_timers: List[Any] = []
        self.last_message: str = ""
        self._enigma = ENIGMA2_AVAILABLE and session is not None
        if ENIGMA2_AVAILABLE:
            try:
                super().__init__(session)  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001
                log_exception("SafeScreen.Screen.__init__:%s" % self.__class__.__name__, exc)
                self._enigma = False
                raise
        else:
            append_log("SafeScreen.__init__", "ENIGMA2_AVAILABLE=False; running headless for %s" % self.__class__.__name__)
        _install_action_map(self)
        self._apply_skin()

    # ------------------------------------------------------------------
    def _apply_skin(self) -> None:
        if not ENIGMA2_AVAILABLE:
            return

        try:
            xml = self.load_skin_xml()
            if not xml:
                append_log("_apply_skin", "no XML for %s skin_name=%r" % (self.__class__.__name__, self.skin_name))
                return

            cleaned = _clean_skin_xml(xml)
            if not cleaned:
                append_log("_apply_skin", "empty XML for %s" % self.__class__.__name__)
                return

            class_name = self.__class__.__name__
            # اسم فريد لتجنّب تغلّب شاشة موجودة في `domScreens` على skin المضمّن
            skin_name = "MultiPortalPlayer_" + class_name
            self.skinName = skin_name  # type: ignore[attr-defined]
            self.skin = cleaned  # type: ignore[attr-defined]
            self.skin_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skin_fhd") + os.sep  # type: ignore[attr-defined]
            _ensure_components(self, cleaned)
            append_log("_apply_skin", "loaded %s skinName=%s bytes=%d" % (class_name, skin_name, len(cleaned)))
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
                return fh.read()
        except Exception as exc:  # noqa: BLE001
            log_exception("load_skin_xml:%s" % name, exc)
            return None

    # ------------------------------------------------------------------
    def set_title(self, title: str) -> None:
        self.title_text = title
        if ENIGMA2_AVAILABLE:
            _try(self.setTitle, title)  # type: ignore[attr-defined]

    def set_items(self, items: List[Any]) -> None:
        try:
            self.items = list(items)
            rendered = [_item_text(item) for item in self.items]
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
        except Exception as exc:  # noqa: BLE001
            log_exception("set_items", exc)
            # لا ندع خطأ list إسقاط enigma2؛ `_try` يحمي الاستدعاءات الداخلية
            return None

    # ------------------------------------------------------------------
    def key_ok(self) -> Any:
        """OK؛ كل شاشة يمكنها إعادة تعريفه. handler حقيقي + حماية."""
        try:
            append_log("ActionMap.ok", "key_ok base handler on %s" % self.__class__.__name__)
            refresh = getattr(self, "refresh", None)
            if callable(refresh):
                return refresh()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_ok:%s" % self.__class__.__name__, exc, show_message=True,
                          session=getattr(self, "session", None))
        return None

    def key_cancel(self) -> Any:
        """EXIT/Cancel؛ `Screen.close(self, *retval)` مرة واحدة + logs؛ لا fallbacks تضاعف close."""
        try:
            if getattr(self, "_closing", False):
                append_log("key_cancel", "already closing; skipped duplicate on %s" % self.__class__.__name__)
                return None
            if getattr(self, "_closed", False):
                append_log("key_cancel", "already closed; skipped duplicate on %s" % self.__class__.__name__)
                return None
            self._closing = True
            append_log("key_cancel", "Screen.close(self) called on %s" % self.__class__.__name__)
            close = getattr(self, "close", None)
            if callable(close):
                return close()          # `Screen.close(self)`; one close only
            return None
        except Exception as exc:  # noqa: BLE001
            # لا نفتح شاشات؛ لا session.close fallback؛ لا MessageBox يزادد close. الخطأ يُسجّل فقط.
            log_exception("key_cancel:%s" % self.__class__.__name__, exc)
            return None

    def key_red(self) -> Any:
        try:
            append_log("ActionMap.red", self.__class__.__name__)
            handler = getattr(self, "handle_red", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_red:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_green(self) -> Any:
        try:
            append_log("ActionMap.green", self.__class__.__name__)
            handler = getattr(self, "handle_green", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_green:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_yellow(self) -> Any:
        try:
            append_log("ActionMap.yellow", self.__class__.__name__)
            handler = getattr(self, "handle_yellow", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_yellow:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_blue(self) -> Any:
        try:
            append_log("ActionMap.blue", self.__class__.__name__)
            handler = getattr(self, "handle_blue", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_blue:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_menu(self) -> Any:
        try:
            append_log("ActionMap.menu", self.__class__.__name__)
            handler = getattr(self, "handle_menu", None)
            if callable(handler):
                return handler()
        except Exception as exc:  # noqa: BLE001
            log_exception("key_menu:%s" % self.__class__.__name__, exc, show_message=True, session=getattr(self, "session", None))
        return None

    def key_info(self) -> Any:
        try:
            append_log("ActionMap.info", self.__class__.__name__)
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
        try:
            append_log("ActionMap.direction", "key_%s on %s" % (direction, self.__class__.__name__))
            handler = getattr(self, "handle_" + direction, None)
            if callable(handler):
                return handler()
            try:
                lst = self["list"]  # type: ignore[index]
            except Exception as exc:  # noqa: BLE001 - خارج Enigma2 لا مكوّن قائمة
                log_exception("_key_direction list component", exc)
                lst = None
            method = getattr(lst, direction, None) if lst is not None else None
            if callable(method):
                return method()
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
        """رسالة منقّحة للمستخدم؛ تُحفظ في `last_message` وتُعرض إن أمكن."""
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


def _deliver_on_ui_thread(screen: Any, deliver: Callable[[], None]) -> bool:
    """تسليم callback إلى خيط واجهة Enigma2 عبر eTimer إن توفر."""
    try:
        from enigma import eTimer  # type: ignore
    except Exception as exc:  # noqa: BLE001
        if ENIGMA2_AVAILABLE:
            log_exception("eTimer import", exc)
        return False
    try:
        timer = eTimer()
        timer.timeout.connect(deliver)
        timers = getattr(screen, "_ui_timers", None)
        if isinstance(timers, list):
            timers.append(timer)  # منع جمع القمامة قبل الإطلاق
        try:
            timer.start(0, True)  # single-shot
        except TypeError:
            timer.start(0)
        return True
    except Exception as exc:  # noqa: BLE001
        log_exception("eTimer deliver", exc)
        return False


def run_background(screen: Any, work: Callable[[], Any],
                   on_done: Callable[[Any, Optional[BaseException]], None],
                   executor: Any = None) -> Any:
    """تنفيذ `work` في الخلفية (لا على خيط الواجهة) ثم إشعار `on_done`."""

    def job() -> None:
        try:
            result, exc = work(), None
        except BaseException as err:  # noqa: BLE001 - يُسلَّم للشاشة لعرضه منقّحاً
            result, exc = None, err

        def deliver() -> None:
            try:
                on_done(result, exc)
            except Exception as done_exc:  # noqa: BLE001
                log_exception("run_background on_done:%s" % screen.__class__.__name__, done_exc,
                              show_message=True, session=getattr(screen, "session", None))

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
    handler_name = "key_" + key
    append_log("ActionMap", "before key=%s screen=%s handler_name=%s" % (key, screen.__class__.__name__, handler_name))
    try:
        handler = getattr(screen, handler_name, None)
    except Exception as exc:  # noqa: BLE001
        log_exception("ActionMap.getattr.%s:%s" % (key, screen.__class__.__name__), exc,
                      show_message=True, session=getattr(screen, "session", None))
        return None
    append_log("ActionMap", "key=%s screen=%s handler=%s callable=%s" % (
        key, screen.__class__.__name__, handler_name if handler else "none", callable(handler)))
    if not callable(handler):
        return None
    try:
        result = handler()
        append_log("ActionMap", "after key=%s screen=%s result=%r" % (key, screen.__class__.__name__, result))
        return result
    except Exception as exc:  # noqa: BLE001
        log_exception("ActionMap.%s:%s" % (key, screen.__class__.__name__), exc, show_message=True,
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
    try:
        action_map = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions", "MenuActions", "InfoActions"],
            actions,
            prio=0,
        )
        screen["actions"] = action_map
        append_log("ActionMap", "installed for %s keys=%s" % (screen.__class__.__name__, ",".join(keys)))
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
    if not ENIGMA2_AVAILABLE:
        return
    try:
        component = screen[name]
    except Exception as exc:  # noqa: BLE001
        log_exception("_set_component_text component=%s" % name, exc)
        return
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
    """تحويل عنصر نموذج إلى سطر نصي مضمون لـ MenuList."""
    if item is None:
        return ""
    if isinstance(item, str):
        return redact_text(item)
    if isinstance(item, (tuple, list)):
        return " - ".join(_item_text(x) for x in item if x not in (None, ""))
    if isinstance(item, dict):
        name = item.get("name") or item.get("title") or item.get("label") or item.get("url") or ""
        kind = item.get("kind") or item.get("type") or item.get("source_type") or ""
        extra = item.get("url") or item.get("category") or item.get("group") or ""
        parts = [str(x) for x in (name, kind, extra) if x not in (None, "")]
        return redact_text(" - ".join(parts)) if parts else redact_text(item)
    return redact_text(item)


def _ensure_components(screen: Any, xml: str) -> None:
    """إنشاء components المطلوبة قبل `readSkin` حتى لا تظهر SkinError صامتة."""
    try:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(xml)
    except Exception as exc:  # noqa: BLE001
        log_exception("_ensure_components XML parse", exc)
        return

    for widget in root.findall("widget"):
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
            append_log("_ensure_components", "no component created for name=%r" % name)


__all__ = ["SafeScreen", "ENIGMA2_AVAILABLE", "_set_component_text",
           "run_background", "show_message"]
