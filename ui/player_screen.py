# -*- coding: utf-8 -*-
"""
مشغّل خاص (ui.player_screen) — MoviePlayer مع تنقّل بين القنوات.

على الجهاز (OpenATV) كان MoviePlayer القياسي يفتح نوافذ الجهاز عند
up/down (قائمة قنوات النظام) ولا يتنقّل داخل قائمة الإضافة. هذا
المشغّل يرث MoviePlayer ويتجاوز طرق InfoBar التي تربطها خرائطه
الافتراضية، ويضيف ActionMap بأولوية أعلى:

- up / CH+ : العنصر التالي في القائمة الظاهرة (مع التفاف)
- down / CH- : العنصر السابق
- OK / INFO : شريط المعلومات (لا قائمة قنوات الجهاز)
- EXIT / Cancel : إغلاق المشغّل والرجوع لقائمة القنوات مباشرة
- left/right وبقية أزرار MoviePlayer (pause/audio/subtitle) كما هي

حلّ رابط العنصر التالي (Stalker create_link خصوصاً) يتم في الخلفية
عبر MediaScreen، والتسليم لخيط الواجهة بآليتها الحالية. لا خصائص
باسم يظلّل Screen/dict (لا items/sources/title/onClose إلخ).
"""
from __future__ import annotations

from typing import Any, Callable, List, Optional

try:
    from .crash_logger import append_log, log_exception
    from .base_screen import (KEY_CHANNELDOWN, KEY_CHANNELUP, KEY_DOWN,
                              KEY_LEFT, KEY_RIGHT, KEY_LEFT, KEY_RIGHT, KEY_UP, RAW_DEDUPE_SECONDS, bind_raw_keys,
                              unbind_raw_keys)
    from ..redact import redact_text
except ImportError:  # pragma: no cover
    from crash_logger import append_log, log_exception  # type: ignore
    from base_screen import (KEY_CHANNELDOWN, KEY_CHANNELUP, KEY_DOWN,  # type: ignore
                             KEY_LEFT, KEY_RIGHT, KEY_LEFT, KEY_RIGHT, KEY_UP, RAW_DEDUPE_SECONDS, bind_raw_keys,
                             unbind_raw_keys)
    from redact import redact_text  # type: ignore

import time as _time

try:  # Enigma2
    from Screens.InfoBar import MoviePlayer as _MoviePlayerBase  # type: ignore
    MOVIEPLAYER_AVAILABLE = True
except Exception:  # noqa: BLE001 - غيابه يعني سقوط MediaScreen الآمن
    _MoviePlayerBase = object  # type: ignore
    MOVIEPLAYER_AVAILABLE = False

_VALID_SCHEMES = ("http", "https", "rtsp", "rtmp", "udp", "rtp")



try:
    from Screens.Screen import Screen as _ScreenBase  # type: ignore
except Exception:  # noqa: BLE001
    _ScreenBase = object  # type: ignore


class SeekbarOverlayScreen(_ScreenBase):  # type: ignore[misc,valid-type]
    """طبقة شريط تمرير مرئي فوق الفيلم/المسلسل فقط."""

    skin = """
    <screen name="MppSeekbarOverlay" position="0,0" size="1920,1080" flags="wfNoBorder" backgroundColor="transparent">
      <widget name="seekBg" position="110,930" size="1700,110" backgroundColor="#101820" zPosition="10" />
      <widget name="seekLabel" position="140,940" size="1640,46" font="Regular;36" foregroundColor="#ffffff" backgroundColor="#101820" halign="center" valign="center" zPosition="11" transparent="1" />
      <widget name="seekBar" position="140,996" size="1640,20" backgroundColor="#3a4652" foregroundColor="#37c978" borderWidth="1" borderColor="#ffffff" zPosition="11" />
      <widget name="subBg" position="260,720" size="1400,140" backgroundColor="#000000" zPosition="9" />
      <widget name="subLabel" position="280,728" size="1360,124" font="Regular;54" foregroundColor="#FFEB3B" backgroundColor="#000000" halign="center" valign="center" zPosition="12" transparent="1" />
    </screen>
    """

    def __init__(self, session=None, on_key=None):
        self._on_key = on_key
        try:
            from Components.Label import Label  # type: ignore
            from Components.ProgressBar import ProgressBar  # type: ignore
            self["seekBg"] = Label("")
            self["seekLabel"] = Label("")
            self["seekBar"] = ProgressBar()
            self["subBg"] = Label("")
            self["subLabel"] = Label("")
        except Exception as exc:  # noqa: BLE001
            log_exception("SeekbarOverlay components", exc)
        if MOVIEPLAYER_AVAILABLE:
            super().__init__(session)
            try:
                from Components.ActionMap import ActionMap  # type: ignore
                self["seekActions"] = ActionMap(
                    ["OkCancelActions", "DirectionActions",
                     "InfobarShowHideActions", "ColorActions"],
                    {"cancel": lambda: self._key("exit"),
                     "exit": lambda: self._key("exit"),
                     "back": lambda: self._key("exit"),
                     "right": lambda: self._key("right"),
                     "left": lambda: self._key("left"),
                     "ok": lambda: self._key("ok"),
                     "blue": lambda: self._key("blue"),
                     "info": lambda: self._key("ok")}, prio=-10)
            except Exception as exc:  # noqa: BLE001
                log_exception("SeekbarOverlay actions", exc)
        else:
            self.session = session

    def arm_auto_close(self, seconds=5.0):
        try:
            from enigma import eTimer  # type: ignore
            timer = getattr(self, "_auto_timer", None)
            if timer is None:
                timer = eTimer()
                timer.callback.append(lambda: self._key("timeout"))
                self._auto_timer = timer
            timer.stop()
            timer.start(int(seconds * 1000), True)
        except Exception as exc:  # noqa: BLE001
            log_exception("SeekbarOverlay timer", exc)

    def _key(self, name):
        if callable(self._on_key):
            self._on_key(name)

    def _show(self, name, visible):
        try:
            comp = self[name]
        except Exception:
            return
        for target in (comp, getattr(comp, "instance", None)):
            fn = getattr(target, "show" if visible else "hide", None)
            if callable(fn):
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001
                    log_exception("overlay visibility", exc)
                break

    def set_seek_visible(self, visible):
        for name in ("seekBg", "seekLabel", "seekBar"):
            self._show(name, visible)

    @staticmethod
    def _wrap(text, size):
        # لفّ السطر الطويل سطرين عند الأحجام الضخمة حتى لا يخرج عن الشاشة
        width = 1760 if size >= 84 else 1360
        limit = max(18, int(width / (size * 0.52)))
        out = []
        for line in str(text or "").split("\n"):
            while len(line) > limit:
                cut = line.rfind(" ", 0, limit)
                if cut < limit // 3:
                    cut = limit
                out.append(line[:cut].strip())
                line = line[cut:].strip()
            out.append(line)
        return "\n".join(out[:3])

    def set_subtitle(self, text, size=54, color=0xFFEB3B, bg=True, pos=1):
        text = self._wrap(text, size)
        height = int(size * 2.6)
        y = 930 - height - int(pos or 0) * 70
        wide = size >= 84
        bg_x, bg_w = (60, 1800) if wide else (260, 1400)
        lab_x, lab_w = (80, 1760) if wide else (280, 1360)
        try:
            from enigma import ePoint, eSize, gFont, gRGB  # type: ignore
            bgc = self["subBg"].instance
            lab = self["subLabel"].instance
            if bgc is not None:
                bgc.move(ePoint(bg_x, y)); bgc.resize(eSize(bg_w, height))
                bgc.setBackgroundColor(gRGB(0x000000))
            if lab is not None:
                lab.move(ePoint(lab_x, y + 8))
                lab.resize(eSize(lab_w, height - 16))
                lab.setFont(gFont("Regular", size))
                lab.setForegroundColor(gRGB(color))
                lab.setBackgroundColor(gRGB(0x000000))
        except Exception as exc:  # noqa: BLE001
            log_exception("overlay subtitle style", exc)
        try:
            self["subLabel"].setText(text or "")
        except Exception as exc:  # noqa: BLE001
            log_exception("overlay subtitle text", exc)
        self._show("subBg", bool(text) and bg)
        self._show("subLabel", bool(text))

    def update_seek(self, text, pct):
        try:
            self["seekLabel"].setText(text)
            bar = self["seekBar"]
            if hasattr(bar, "setValue"):
                bar.setValue(pct)
            elif hasattr(bar, "value"):
                bar.value = pct
        except Exception as exc:  # noqa: BLE001
            log_exception("SeekbarOverlay update", exc)


class ChannelPlayerScreen(_MoviePlayerBase):  # type: ignore[misc,valid-type]
    """MoviePlayer بتنقّل داخل قائمة الإضافة لا قنوات الجهاز."""

    skin = """
    <screen name="ChannelPlayerScreen" position="0,0" size="1920,1080" flags="wfNoBorder" backgroundColor="transparent">
      <widget name="mppSeekBg" position="110,940" size="1700,96" backgroundColor="#101820" zPosition="10" />
      <widget name="mppSeekLabel" position="140,950" size="1640,44" font="Regular;34" foregroundColor="#ffffff" backgroundColor="#101820" halign="center" valign="center" zPosition="11" transparent="1" />
      <widget name="mppSeekBar" position="140,1002" size="1640,18" backgroundColor="#3a4652" foregroundColor="#37c978" borderWidth="1" borderColor="#ffffff" zPosition="11" />
      <widget name="mppSubBg" position="260,800" size="1400,120" backgroundColor="#000000" zPosition="9" />
      <widget name="mppSubLabel" position="280,810" size="1360,100" font="Regular;44" foregroundColor="#ffffff" backgroundColor="#000000" halign="center" valign="center" zPosition="12" transparent="1" />
    </screen>
    """

    def __init__(self, session: Any = None, serviceref: Any = None,
                 playlist_items: Optional[List[Any]] = None,
                 playlist_index: int = 0,
                 zap_resolver: Optional[Callable[..., None]] = None,
                 on_index_changed: Optional[Callable[..., None]] = None,
                 on_save_resume: Optional[Callable[[], None]] = None,
                 *args: Any, **kwargs: Any) -> None:
        # كل الوسائط موضعية: openWithCallback في بعض صور OpenATV لا
        # يقبل kwargs، فكان فتح المشغّل يفشل ويسقط لـMoviePlayer
        # القياسي الذي يفتح Movie Selection عند up/down.
        # خصائصنا قبل super().__init__ لأن MoviePlayer يربط خرائطه
        # الافتراضية بطرقنا المتجاوزة أثناء إنشائه.
        self._playlist = list(playlist_items or [])
        self._playlist_index = int(playlist_index or 0)
        if self._playlist:
            self._playlist_index %= len(self._playlist)
        self._zap_resolver = zap_resolver
        self._on_index_changed = on_index_changed
        self._on_save_resume = on_save_resume
        self._zap_seq = 0
        self._zap_target: Optional[int] = None
        self._last_zap_at = 0.0
        self._last_zap_delta = 0
        self._player_closed = False
        self._player_closing = False
        self._raw_bound = False
        self._last_raw_zap: Optional[Any] = None
        self._raw_key_callback = self._on_raw_key
        self._infobar_shown = 0
        self._last_zap_error: Optional[str] = None
        self._last_seek_at = 0.0
        self._last_seek_dir = 0
        self._seek_count = 0
        self._seekbar_until = 0.0
        self._seekbar_timer = None
        self._seekbar_overlay = None
        self._sub_cues = []
        self._sub_preview_until = 0.0
        self._sub_delay_ms = 0
        self._dialog_open = False
        self._dialog_until = 0.0
        self._exec_active = True  # حتى أول execEnd (حوار/طبقة فوقه)
        self._last_blue_at = 0.0
        self._sub_loaded_for = None
        self._sub_menu_screen = None
        self._sub_menu_timer = None
        if MOVIEPLAYER_AVAILABLE:
            super().__init__(session, serviceref)
        else:  # pragma: no cover - MediaScreen لا يفتحه عند غياب MoviePlayer
            self.session = session
            self.serviceref = serviceref
        self._install_seekbar()
        self._install_player_action_map()
        self._bind_raw_zap_keys()
        # تنظيف عند الإغلاق عبر onClose القياسية إن وُجدت
        on_close = getattr(self, "onClose", None)
        if isinstance(on_close, list):
            on_close.append(self._cleanup_player)

    # ------------------------------------------------------------------
    # ActionMap خاص بأولوية تتغلب على خرائط InfoBar الافتراضية
    # ------------------------------------------------------------------
    def _install_player_action_map(self) -> None:
        try:
            from Components.ActionMap import ActionMap  # type: ignore
        except Exception as exc:  # noqa: BLE001 - خارج Enigma2
            if MOVIEPLAYER_AVAILABLE:
                log_exception("ChannelPlayer ActionMap import", exc)
            return
        actions = {
            # InfobarChannelSelection
            "switchChannelUp": self.show_active_list,
            "switchChannelDown": self.show_recent_list,
            "switchChannelList": self.show_infobar,
            "zapUp": self.zap_next,
            "zapDown": self.zap_previous,
            "channelUp": self.zap_next,
            "channelDown": self.zap_previous,
            # DirectionActions
            "up": self.zap_next,
            "down": self.zap_previous,
            # أفعال فتح أفلام الجهاز المحلية: شريط معلومات لا نافذة أفلام
            "showMovies": self.show_infobar,
            "showMovieSelection": self.show_infobar,
            "openMovieList": self.show_infobar,
            "openMovieSelection": self.show_infobar,
            "movieList": self.show_infobar,
            "showMovieList": self.show_infobar,
            # OkCancelActions / InfobarShowHideActions
            "ok": self.show_channel_info,
            "info": self.show_infobar,
            "cancel": self.close_player,
            "exit": self.close_player,
            "back": self.close_player,
            "blue": self.show_subtitle_menu,
        }
        try:
            self["mppPlayerActions"] = ActionMap(
                ["InfobarChannelSelection", "DirectionActions",
                 "OkCancelActions", "InfobarShowHideActions",
                 "InfobarMovieSelectionActions", "MoviePlayerActions",
                 "ColorActions"],
                actions,
                # أولوية سالبة = تُعالج قبل خرائط InfoBar الافتراضية
                # (prio=0) فلا تفتح up/down نوافذ الجهاز.
                prio=-10,
            )
        except Exception as exc:  # noqa: BLE001
            log_exception("ChannelPlayer ActionMap install", exc)

    # ------------------------------------------------------------------
    # اعتراض خام up/down/CH قبل خرائط الجهاز (left/right seek يبقى)
    # ------------------------------------------------------------------
    def _bind_raw_zap_keys(self) -> None:
        if not MOVIEPLAYER_AVAILABLE or getattr(self, "_raw_bound", False):
            return
        if getattr(self, "_player_closed", False):
            return
        if bind_raw_keys(self._raw_key_callback):
            self._raw_bound = True

    def _unbind_raw_zap_keys(self) -> None:
        if not getattr(self, "_raw_bound", False):
            return
        self._raw_bound = False
        unbind_raw_keys(self._raw_key_callback)

    def _raw_zap_recent(self, delta: int) -> bool:
        last = getattr(self, "_last_raw_zap", None)
        return bool(last and last[0] == delta
                    and _time.monotonic() - last[1] < RAW_DEDUPE_SECONDS)

    def _dialog_is_open(self) -> bool:
        return bool(getattr(self, "_dialog_open", False)
                    or _time.monotonic() < getattr(self, "_dialog_until", 0.0))

    def _on_raw_key(self, key: Any, flag: Any = 0, *args: Any) -> int:
        """callback eActionMap: 1=handled؛ left/right لا تُعترض (seek).

        المفاتيح الخام تبقى مربوطة حتى وطبقة الترجمة/الشريط فوق
        الفيلم (execEnd لا يفكّها)، وإلا مات الزر الأزرق بعد تفعيل
        الترجمة. أثناء حوارنا (قائمة الترجمة) أو حوار نظام بلا طبقة
        نمرّر المفاتيح للحوار نفسه.
        """
        if self._dialog_is_open():
            # كل ضغطة داخل قائمة الترجمة تجدّد مهلة بقائها
            if getattr(self, "_sub_menu_screen", None) is not None and flag == 0:
                self._arm_sub_menu_timer()
            return 0
        digit = {2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6, 8: 7, 9: 8,
                 10: 9, 11: 0}.get(key)
        if digit is not None and self._is_vod():
            # أرقام التحكم بالترجمة أثناء الفيلم؛ في المباشر تمرّ كما هي
            if flag == 0:
                self._sub_digit(digit)
            return 1
        if not getattr(self, "_exec_active", False) and \
                getattr(self, "_seekbar_overlay", None) is None:
            return 0
        if key in (KEY_CHANNELUP, KEY_RIGHT):
            if flag == 0:
                if key == KEY_RIGHT and self._is_vod():
                    self.seek_relative(1)
                else:
                    self.show_active_list()
            return 1
        if key in (KEY_CHANNELDOWN, KEY_LEFT):
            if flag == 0:
                if key == KEY_LEFT and self._is_vod():
                    self.seek_relative(-1)
                else:
                    self.show_recent_list()
            return 1
        if key == 174:  # KEY_EXIT
            if flag == 0:
                if getattr(self, "_seekbar_overlay", None) is not None:
                    self._seekbar_overlay_key("exit")
                else:
                    self.close_player()
            return 1
        if key == 401:  # KEY_BLUE
            if flag == 0 and self._is_vod():
                now = _time.monotonic()
                if now - getattr(self, "_last_blue_at", 0.0) > 0.6:
                    self._last_blue_at = now
                    self.show_subtitle_menu()
            return 1
        delta = {KEY_UP: 1, KEY_DOWN: -1}.get(key)
        if delta is None:
            return 0
        if getattr(self, "_player_closed", False):
            self._unbind_raw_zap_keys()
            return 0
        if flag == 1:
            return 1  # break: ابتلعه بلا زاب
        if getattr(self, "_player_closing", False):
            return 1  # إغلاق مؤجل: ابتلع حتى لا تصل للجهاز
        self._last_raw_zap = (delta, _time.monotonic())
        try:
            self._zap(delta, source='raw')
        except Exception as exc:  # noqa: BLE001 - لا إسقاط enigma2
            log_exception("ChannelPlayer raw key", exc)
        return 1

    def execBegin(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        self._exec_active = True
        result = None
        super_exec = getattr(super(), "execBegin", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(super_exec):
            result = super_exec(*args)
        if not getattr(self, "_player_closed", False):
            self._bind_raw_zap_keys()
            try:
                if getattr(self, "_seekbar_timer", None) is not None:
                    self._seekbar_timer.start(250, False)
            except Exception as exc:
                log_exception("seekbar timer restart", exc)
            if self._is_vod() and not getattr(self, "_seekbar_shown_once", False):
                self._seekbar_shown_once = True
                self.show_seekbar()
            if self._is_vod():
                self._load_saved_subtitle()
        return result

    def execEnd(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        # لا نفكّ المفاتيح الخام: طبقة الترجمة فوق الفيلم تُطلق
        # execEnd، وفكّها كان يقتل الزر الأزرق بعد تفعيل الترجمة.
        # _on_raw_key يمرّر المفاتيح للحوار عندما يكون مفتوحاً.
        self._exec_active = False
        super_exec = getattr(super(), "execEnd", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(super_exec):
            return super_exec(*args)
        return None

    # ------------------------------------------------------------------
    # تجاوز طرق InfoBar التي تربطها الخرائط الافتراضية
    # ------------------------------------------------------------------
    def switchChannelUp(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        return self.zap_next(source='infobar')

    def switchChannelDown(self, *args: Any) -> Any:  # noqa: N802
        return self.zap_previous(source='infobar')

    def zapUp(self, *args: Any) -> Any:  # noqa: N802
        return self.zap_next(source='infobar')

    def zapDown(self, *args: Any) -> Any:  # noqa: N802
        return self.zap_previous(source='infobar')

    def switchChannelList(self, *args: Any) -> Any:  # noqa: N802
        # up/down في InfoBar يفتحان قائمة قنوات الجهاز؛ عندنا شريط معلومات
        return self.show_infobar()

    def openServiceList(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    # طرق فتح أفلام الجهاز المحلية في InfoBar/MoviePlayer: على الجهاز
    # up/down لخدمة 4097 فتحا Movie Selection على القرص الخارجي؛
    # عندنا شريط معلومات فقط مهما كان الزر/السياق الذي ناداها.
    def showMovies(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def showMovieSelection(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def openMovieList(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def openMovieSelection(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def movieList(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def showMovieList(self, *args: Any) -> Any:  # noqa: N802
        return self.show_infobar()

    def leavePlayer(self, *args: Any) -> Any:  # noqa: N802
        # EXIT يرجع لقائمة القنوات مباشرة، بلا حوار "إيقاف التشغيل؟"
        return self.close_player()

    def handleLeave(self, *args: Any) -> Any:  # noqa: N802
        return self.close_player()

    # ------------------------------------------------------------------
    # شريط المعلومات / الإغلاق
    # ------------------------------------------------------------------

    def _show_choice(self, title, entries):
        try:
            from Screens.ChoiceBox import ChoiceBox
            self._dialog_open = True
            self.session.openWithCallback(self._choice_made, ChoiceBox,
                                          title=title, list=entries)
        except Exception as exc:
            log_exception("player choice", exc)
            self.show_infobar()

    def _is_vod(self) -> bool:
        item = self.current_playlist_item() if hasattr(
            self, "_playlist") else None
        kind = getattr(getattr(item, "kind", None), "value",
                       getattr(item, "kind", ""))
        return str(kind).lower() in ("vod", "movie", "series", "episode")


    # ------------------------------------------------------------------
    # شريط تمرير مرئي للأفلام/المسلسلات فقط
    # ------------------------------------------------------------------
    def _install_seekbar(self) -> None:
        if not MOVIEPLAYER_AVAILABLE:
            return
        try:
            from Components.Label import Label  # type: ignore
            from Components.ProgressBar import ProgressBar  # type: ignore
            self["mppSeekBg"] = Label("")
            self["mppSeekLabel"] = Label("")
            self["mppSeekBar"] = ProgressBar()
            self["mppSubBg"] = Label("")
            self["mppSubLabel"] = Label("")
            self._seekbar_set_visible(False)
            self._sub_set_visible(False)
            self._apply_sub_style()
            from enigma import eTimer  # type: ignore
            self._seekbar_timer = eTimer()
            self._seekbar_timer.callback.append(self._seekbar_tick)
            self._seekbar_timer.start(250, False)
        except Exception as exc:  # noqa: BLE001
            log_exception("ChannelPlayer seekbar install", exc)

    def _seekbar_set_visible(self, visible: bool) -> None:
        for name in ("mppSeekBg", "mppSeekLabel", "mppSeekBar"):
            try:
                comp = self[name]
            except Exception:
                continue
            for target in (comp, getattr(comp, "instance", None)):
                fn = getattr(target, "show" if visible else "hide", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception as exc:  # noqa: BLE001
                        log_exception("seekbar visibility", exc)
                    break

    @staticmethod
    def _fmt_time(seconds: float) -> str:
        seconds = max(0, int(seconds))
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)

    def _seekbar_tick(self) -> None:
        if getattr(self, "_player_closed", False) or \
                getattr(self, "_player_closing", False):
            return
        if not self._is_vod():
            self._seekbar_set_visible(False)
            self._sub_set_visible(False)
            return
        self._sub_tick()
        if _time.monotonic() > getattr(self, "_seekbar_until", 0.0):
            self._seekbar_set_visible(False)
            overlay = getattr(self, "_seekbar_overlay", None)
            if overlay is not None and hasattr(overlay, "set_seek_visible"):
                overlay.set_seek_visible(False)
            if not getattr(self, "_sub_cues", None) and \
                    _time.monotonic() >= getattr(
                        self, "_sub_preview_until", 0.0):
                self._close_seekbar_overlay()
            return
        self._seekbar_refresh()

    def _seekbar_refresh(self) -> None:
        pos = length = None
        try:
            service = self.session.nav.getCurrentService()
            seek = service.seek() if service is not None else None
            if seek is not None:
                r = seek.getPlayPosition()
                if isinstance(r, (tuple, list)) and len(r) >= 2 and not r[0]:
                    pos = r[1] / 90000.0
                r = seek.getLength()
                if isinstance(r, (tuple, list)) and len(r) >= 2 and not r[0] and r[1] > 0:
                    length = r[1] / 90000.0
        except Exception as exc:  # noqa: BLE001
            log_exception("ChannelPlayer seekbar position", exc)
        if pos is not None and length and pos > length:
            pos = length
        try:
            if pos is not None and length:
                pct = max(0, min(100, int(pos * 100 / length)))
                text = "الموضع %s من %s — %d%% — يمين/يسار تقديم/تأخير — الأزرق: الترجمة — الأرقام: تحكم بالترجمة" % (
                    self._fmt_time(pos), self._fmt_time(length), pct)
            elif pos is not None:
                pct = 0
                text = "الموضع %s — يمين/يسار تقديم/تأخير — الأزرق: الترجمة — الأرقام: تحكم بالترجمة" % self._fmt_time(pos)
            else:
                pct = 0
                text = "يمين/يسار تقديم/تأخير — الأزرق: الترجمة — الأرقام: تحكم بالترجمة"
            self["mppSeekLabel"].setText(text)
            bar = self["mppSeekBar"]
            if hasattr(bar, "setValue"):
                bar.setValue(pct)
            elif hasattr(bar, "value"):
                bar.value = pct
            overlay = getattr(self, "_seekbar_overlay", None)
            if overlay is not None:
                overlay.update_seek(text, pct)
        except Exception as exc:  # noqa: BLE001
            log_exception("ChannelPlayer seekbar refresh", exc)

    def _close_seekbar_overlay(self) -> None:
        overlay = getattr(self, "_seekbar_overlay", None)
        self._seekbar_overlay = None
        if overlay is not None:
            try:
                overlay.close()
            except Exception as exc:  # noqa: BLE001
                log_exception("seekbar overlay close", exc)

    def _seekbar_overlay_key(self, name: str) -> None:
        if name == "timeout":
            self._seekbar_until = 0.0
            self._seekbar_set_visible(False)
            overlay = getattr(self, "_seekbar_overlay", None)
            if overlay is not None and hasattr(overlay, "set_seek_visible"):
                overlay.set_seek_visible(False)
            if not getattr(self, "_sub_cues", None):
                self._close_seekbar_overlay()
        elif name == "blue":
            self._close_seekbar_overlay()
            self.show_subtitle_menu()
        elif name == "exit":
            # إغلاق المشغّل وطبقة الترجمة فوقه يُرفض (ليس modal)؛
            # أغلق الطبقة أولاً ثم أجّل إغلاق المشغّل لحظة قصيرة،
            # وامنع إعادة إنشاء الطبقة من مؤقّت الترجمة أثناء الإغلاق.
            self._player_closing = True
            self._close_seekbar_overlay()
            try:
                from enigma import eTimer  # type: ignore
                timer = eTimer()
                timer.callback.append(self.close_player)
                timer.start(500, True)
                self._sub_close_timer = timer
            except Exception:
                self.close_player()
        elif name == "right":
            self.seek_relative(1)
        elif name == "left":
            self.seek_relative(-1)
        elif name == "ok":
            self.show_seekbar()

    def show_seekbar(self, seconds: float = 5.0) -> None:
        if not self._is_vod():
            return
        self._seekbar_until = _time.monotonic() + seconds
        if getattr(self, "_seekbar_overlay", None) is None and MOVIEPLAYER_AVAILABLE:
            try:
                self._seekbar_overlay = self.session.open(
                    SeekbarOverlayScreen, self._seekbar_overlay_key)
            except Exception:  # noqa: BLE001
                self._seekbar_overlay = None
        overlay = getattr(self, "_seekbar_overlay", None)
        if overlay is not None and hasattr(overlay, "set_seek_visible"):
            overlay.set_seek_visible(True)
        if overlay is not None and hasattr(overlay, "arm_auto_close"):
            overlay.arm_auto_close(seconds)
        self._seekbar_refresh()
        self._seekbar_set_visible(True)

    def seek_relative(self, direction: int) -> bool:
        """فيلم/مسلسل: يمين/يسار تقديم/تأخير 30ث، تكرار سريع 5د."""
        now = _time.monotonic()
        if direction == self._last_seek_dir and now - self._last_seek_at < 1.5:
            self._seek_count += 1
        else:
            self._seek_count = 1
        self._last_seek_dir = direction
        self._last_seek_at = now
        seconds = 300 if self._seek_count >= 3 else 30
        try:
            service = self.session.nav.getCurrentService()
            seek = service.seek() if service is not None else None
            if seek is None:
                self.show_seekbar()
                return False
            seek.seekRelative(direction, seconds * 90000)
            append_log("player.seek", "dir=%+d seconds=%d" % (direction, seconds))
            self.show_seekbar()
            return True
        except Exception as exc:  # noqa: BLE001
            log_exception("ChannelPlayer seek", exc)
            self.show_seekbar()
            return False



    # ---- ترجمتنا المعروضة: إعدادات محفوظة ومعاينة فورية ----
    def _data_dir(self):
        try:
            from ..storage import get_writable_data_dir
        except Exception:
            try:
                from storage import get_writable_data_dir  # type: ignore
            except Exception:
                return "/etc/enigma2/MultiPortalPlayer"
        try:
            return get_writable_data_dir(create=False)
        except Exception:
            return "/etc/enigma2/MultiPortalPlayer"

    def _sub_settings(self):
        try:
            from ..app_settings import load_settings
        except Exception:
            from app_settings import load_settings  # type: ignore
        return load_settings(self._data_dir())

    def _sub_set_visible(self, visible):
        for name in ("mppSubBg", "mppSubLabel"):
            try:
                comp = self[name]
            except Exception:
                continue
            for target in (comp, getattr(comp, "instance", None)):
                fn = getattr(target, "show" if visible else "hide", None)
                if callable(fn):
                    try: fn()
                    except Exception as exc: log_exception("sub visibility", exc)
                    break

    def _apply_sub_style(self):
        try:
            st = self._sub_settings()
        except Exception as exc:
            log_exception("sub style settings", exc); return
        self._sub_delay_ms = int(st.get("sub_delay_ms") or 0)
        sizes = {"small": 34, "medium": 44, "large": 54, "xlarge": 66, "huge": 84, "xhuge": 104}
        colors = {"white": 0xFFFFFF, "yellow": 0xFFEB3B, "green": 0xA5FF9E}
        size = sizes.get(st.get("sub_size"), 44)
        height = int(size * 2.6)
        y = 930 - height - int(st.get("sub_pos") or 0) * 70
        try:
            from enigma import ePoint, eSize, gFont, gRGB  # type: ignore
            bg = self["mppSubBg"].instance
            lab = self["mppSubLabel"].instance
            wide = size >= 84
            if bg is not None:
                bg.move(ePoint(60 if wide else 260, y))
                bg.resize(eSize(1800 if wide else 1400, height))
                bg.setBackgroundColor(gRGB(0x000000))
            if lab is not None:
                lab.move(ePoint(80 if wide else 280, y + 8))
                lab.resize(eSize(1760 if wide else 1360, height - 16))
                lab.setFont(gFont("Regular", size))
                lab.setForegroundColor(gRGB(colors.get(st.get("sub_color"), 0xFFFFFF)))
                lab.setBackgroundColor(gRGB(0x000000))
            self._sub_bg_on = st.get("sub_bg") != "none"
            append_log("player.subtitle",
                       "style size=%d y=%d bg=%s lab_inst=%s bg_inst=%s" % (
                           size, y, self._sub_bg_on, lab is not None,
                           bg is not None))
        except Exception as exc:
            log_exception("sub style apply", exc)

    def _ensure_overlay(self):
        if getattr(self, "_player_closing", False) or \
                getattr(self, "_player_closed", False):
            return None
        overlay = getattr(self, "_seekbar_overlay", None)
        if overlay is None and MOVIEPLAYER_AVAILABLE:
            try:
                overlay = self.session.open(
                    SeekbarOverlayScreen, self._seekbar_overlay_key)
                self._seekbar_overlay = overlay
                if hasattr(overlay, "set_seek_visible"):
                    overlay.set_seek_visible(False)
            except Exception as exc:  # noqa: BLE001
                log_exception("subtitle overlay open", exc)
                overlay = None
        return overlay

    def _sub_show_text(self, text):
        overlay = self._ensure_overlay() if text else getattr(
            self, "_seekbar_overlay", None)
        if overlay is not None and hasattr(overlay, "set_subtitle"):
            st = {}
            try:
                st = self._sub_settings()
            except Exception as exc:  # noqa: BLE001
                log_exception("sub show settings", exc)
            sizes = {"small": 34, "medium": 44, "large": 54, "xlarge": 66, "huge": 84, "xhuge": 104}
            colors = {"white": 0xFFFFFF, "yellow": 0xFFEB3B,
                      "green": 0xA5FF9E}
            overlay.set_subtitle(
                text or "", sizes.get(st.get("sub_size"), 44),
                colors.get(st.get("sub_color"), 0xFFFFFF),
                st.get("sub_bg") != "none", int(st.get("sub_pos") or 0))
            return
        try:
            self["mppSubLabel"].setText(text or "")
        except Exception as exc:
            log_exception("sub set text", exc)
        if text:
            # خلفية حسب الإعداد: إخفاء لوحة الخلفية عند "دون خلفية"
            try:
                comp = self["mppSubBg"]
                target = getattr(comp, "instance", None) or comp
                (target.show if getattr(self, "_sub_bg_on", True) else target.hide)()
            except Exception as exc:
                log_exception("sub bg visibility", exc)
            try:
                self["mppSubLabel"].show()
                if self["mppSubLabel"].instance is not None:
                    self["mppSubLabel"].instance.show()
            except Exception as exc: log_exception("sub label show", exc)
        else:
            self._sub_set_visible(False)

    def _sub_tick(self):
        if getattr(self, "_sub_cues", None) and not getattr(self, "_sub_diag_logged", False):
            self._sub_diag_logged = True
            append_log("player.subtitle", "tick cues=%d preview_left=%.1f" % (
                len(self._sub_cues), getattr(self, "_sub_preview_until", 0.0) - _time.monotonic()))
        if _time.monotonic() < getattr(self, "_sub_preview_until", 0.0):
            return
        cues = getattr(self, "_sub_cues", None)
        if not cues:
            if getattr(self, "_sub_current_text", None):
                self._sub_current_text = None
                self._sub_show_text("")
            return
        pos_ms = None
        try:
            service = self.session.nav.getCurrentService()
            seek = service.seek() if service is not None else None
            if seek is not None:
                r = seek.getPlayPosition()
                if isinstance(r, (tuple, list)) and len(r) >= 2 and not r[0]:
                    pos_ms = int(r[1] / 90.0)
        except Exception as exc:
            log_exception("sub position", exc)
        if pos_ms is None:
            if not getattr(self, "_sub_pos_logged", False):
                self._sub_pos_logged = True
                append_log("player.subtitle", "tick pos None")
            return
        try:
            from ..player.subtitles import cue_at
        except Exception:
            from player.subtitles import cue_at  # type: ignore
        text = cue_at(cues, pos_ms, getattr(self, "_sub_delay_ms", 0))
        if text and getattr(self, "_seekbar_overlay", None) is None:
            self._sub_current_text = None  # الطبقة أُغلقت للقائمة: أعد إنشاءها
        if text != getattr(self, "_sub_current_text", None):
            self._sub_current_text = text
            append_log("player.subtitle", "cue pos_ms=%d len=%d" % (pos_ms, len(text)))
            self._sub_show_text(text)

    def _sub_preview(self, seconds=10.0):
        self._apply_sub_style()
        self._sub_preview_until = _time.monotonic() + seconds
        self._sub_current_text = None
        self._sub_show_text("معاينة الترجمة — هكذا سيظهر النص فوق الفيلم")

    def _load_saved_subtitle(self):
        """عند بدء فيلم: إن اختيرت له ترجمة سابقاً شغّلها مباشرة دون بحث."""
        item = self.current_playlist_item() if hasattr(self, "_playlist") else None
        raw_name = getattr(item, "name", "") or ""
        if not raw_name or getattr(self, "_sub_loaded_for", None) == raw_name:
            return
        self._sub_loaded_for = raw_name
        if getattr(self, "_sub_cues", None):
            return
        try:
            from ..player.subtitles import (clean_film_title,
                                            load_subtitle_choice)
        except Exception:
            from player.subtitles import (clean_film_title,  # type: ignore
                                          load_subtitle_choice)
        clean, year = clean_film_title(raw_name)
        path = load_subtitle_choice(self._data_dir(), clean, year)
        if not path:
            return
        self._sub_clean_title = clean
        self._sub_year = year
        def runner():
            try:
                try:
                    from ..player.subtitles import (decode_subtitle_bytes,
                                                    parse_srt_cues)
                except Exception:
                    from player.subtitles import (decode_subtitle_bytes,  # type: ignore
                                                  parse_srt_cues)
                with open(path, "rb") as fh:
                    cues = parse_srt_cues(decode_subtitle_bytes(fh.read()))
            except Exception as exc:  # noqa: BLE001
                log_exception("saved subtitle load", exc)
                cues = []
            def done():
                if cues and not getattr(self, "_player_closed", False):
                    self._sub_cues = cues
                    self._sub_current_text = None
                    self._apply_sub_style()
                    append_log("player.subtitle",
                               "saved choice loaded cues=%d" % len(cues))
                    self._sub_preview(5.0)
            try:
                from enigma import eTimer  # type: ignore
                timer = eTimer(); timer.callback.append(done)
                timer.start(0, True); self._sub_saved_timer = timer
            except Exception:
                done()
        import threading
        threading.Thread(target=runner, daemon=True).start()

    def show_subtitle_menu(self, *args):
        """الأزرق أثناء فيلم/مسلسل: قائمة ترجمة فوق الفيلم.

        إن كانت طبقة الترجمة/الشريط مفتوحة فوق الفيلم فالمشغّل ليس
        الشاشة modal، وفتح القائمة فوراً يرفضه Enigma2 (هذا كان سبب
        موت الأزرق أثناء الترجمة). نغلق الطبقة ونؤجل الفتح لحظة.
        """
        if not self._is_vod() or self._dialog_is_open():
            return True
        if getattr(self, "_seekbar_overlay", None) is not None:
            self._close_seekbar_overlay()
            self._dialog_open = True
            try:
                from enigma import eTimer  # type: ignore
                timer = eTimer()
                timer.callback.append(self._open_subtitle_menu)
                timer.start(500, True)
                self._sub_menu_timer = timer
            except Exception:
                self._dialog_open = False
                self._open_subtitle_menu()
            return True
        return self._open_subtitle_menu()

    def _open_subtitle_menu(self, *args):
        item = self.current_playlist_item() if hasattr(self, "_playlist") else None
        raw_name = getattr(item, "name", "") or ""
        try:
            from ..player.subtitles import clean_film_title, load_subdl_api_key
        except ImportError:
            from player.subtitles import clean_film_title, load_subdl_api_key  # type: ignore
        clean, year = clean_film_title(raw_name)
        self._sub_clean_title = clean
        self._sub_year = year
        entries = []
        embedded_entries = []
        # ترجمة مدمجة من الخدمة (تُعرض أخيراً حتى لا تدفن التحكمات)
        try:
            service = self.session.nav.getCurrentService()
            sub = service.subtitle() if service is not None else None
            tracks = []
            if sub is not None and hasattr(sub, "getSubtitleList"):
                tracks = sub.getSubtitleList() or []
            for i, tr in enumerate(tracks):
                label = str(tr[4]) if len(tr) > 4 and tr[4] else "مدمجة %d" % (i + 1)
                embedded_entries.append(("ترجمة مدمجة: %s" % label, ("embedded", tr)))
            if tracks:
                embedded_entries.insert(0, ("تعطيل الترجمة المدمجة", ("embedded_off", None)))
        except Exception as exc:  # noqa: BLE001
            log_exception("subtitle embedded list", exc)
        has_key = bool(load_subdl_api_key())
        st = self._sub_settings()
        self._sub_lang = st.get("sub_lang") or "ar"
        lang_names = {"ar": "عربية", "en": "إنجليزية", "fr": "فرنسية", "es": "إسبانية", "tr": "تركية"}
        size_names = {"small": "صغير", "medium": "متوسط", "large": "كبير", "xlarge": "كبير جداً", "huge": "ضخم", "xhuge": "ضخم جداً"}
        color_names = {"white": "أبيض", "yellow": "أصفر", "green": "أخضر فاتح"}
        search_label = "بحث ترجمة %s: %s%s" % (lang_names.get(self._sub_lang, self._sub_lang),
            clean or raw_name, (" (%d)" % year) if year else "")
        if not has_key:
            search_label += " — لا مفتاح SubDL"
        entries.append((search_label, ("search", None)))
        try:
            from ..player.subtitles import load_subtitle_choice as _lsc
        except Exception:
            from player.subtitles import load_subtitle_choice as _lsc  # type: ignore
        if getattr(self, "_sub_cues", None) or _lsc(self._data_dir(), clean, year):
            entries.append(("إلغاء الترجمة وإيقافها وفك ارتباطها بالفيلم",
                            ("cancel_sub", None)))
        entries.append(("تأخير الترجمة +0.5 ثانية (الحالي %+.1f)" % (self._sub_delay_ms/1000.0), ("delay", 500)))
        entries.append(("تقديم الترجمة -0.5 ثانية", ("delay", -500)))
        entries.append(("حجم الترجمة: %s" % size_names.get(st.get("sub_size"), st.get("sub_size")), ("cycle", "sub_size")))
        entries.append(("لون الترجمة: %s" % color_names.get(st.get("sub_color"), st.get("sub_color")), ("cycle", "sub_color")))
        entries.append(("خلفية الترجمة: %s" % ("سوداء" if st.get("sub_bg") != "none" else "دون خلفية"), ("cycle", "sub_bg")))
        entries.append(("موضع الترجمة: خطوة %d للأعلى" % int(st.get("sub_pos") or 0), ("cycle", "sub_pos")))
        entries.append(("لغة البحث الافتراضية: %s" % lang_names.get(self._sub_lang, self._sub_lang), ("cycle", "sub_lang")))
        entries.append(("ملاحظة: الترجمة المدمجة المرسومة في صورة الفيلم لا تتغير بهذه التحكمات", ("note", None)))
        entries.extend(embedded_entries)
        self._open_sub_choice(self._subtitle_choice,
                              "الترجمة — %s" % (clean or raw_name), entries)
        return True

    # قائمة الترجمة تبقى مدة كافية للقراءة ثم تختفي وحدها أو بـEXIT،
    # وكل ضغطة داخلها تجدّد المهلة (انظر _on_raw_key).
    _SUB_MENU_SECONDS = 20.0

    def _open_sub_choice(self, callback, title, entries):
        try:
            from Screens.ChoiceBox import ChoiceBox
            self._dialog_open = True
            self._sub_menu_screen = self.session.openWithCallback(
                callback, ChoiceBox, title=title, list=entries)
            self._arm_sub_menu_timer()
        except Exception as exc:  # noqa: BLE001
            self._dialog_open = False
            self._sub_menu_screen = None
            log_exception("subtitle menu", exc)

    def _arm_sub_menu_timer(self):
        try:
            from enigma import eTimer  # type: ignore
            timer = getattr(self, "_sub_menu_timer", None)
            if timer is None:
                timer = eTimer()
                timer.callback.append(self._sub_menu_timeout)
                self._sub_menu_timer = timer
            timer.stop()
            timer.start(int(self._SUB_MENU_SECONDS * 1000), True)
        except Exception as exc:  # noqa: BLE001
            log_exception("subtitle menu timer", exc)

    def _sub_menu_timeout(self):
        screen = getattr(self, "_sub_menu_screen", None)
        self._sub_menu_screen = None
        if screen is not None and self._dialog_is_open():
            append_log("player.subtitle", "menu auto-closed")
            try:
                screen.close(None)  # كأن المستخدم خرج بـEXIT
            except Exception as exc:  # noqa: BLE001
                log_exception("subtitle menu auto close", exc)
                self._dialog_open = False

    def _reopen_subtitle_menu_soon(self):
        # المعاينة تفتح طبقة فوق الفيلم؛ فتح القائمة فوراً بعدها يصطدم
        # بقاعدة modal في Enigma2، فنؤجل إعادة الفتح لحظة قصيرة.
        try:
            from enigma import eTimer  # type: ignore
            timer = eTimer()
            timer.callback.append(self.show_subtitle_menu)
            timer.start(450, True)
            self._sub_reopen_timer = timer
        except Exception:
            self.show_subtitle_menu()

    def _subtitle_choice(self, choice):
        self._dialog_open = False
        self._sub_menu_screen = None
        if not choice:
            self._sub_current_text = None  # إعادة عرض الترجمة بعد إغلاق القائمة
            return
        action, data = choice[1]
        try:
            service = self.session.nav.getCurrentService()
            sub = service.subtitle() if service is not None else None
            if action == "embedded" and sub is not None:
                sub.enableSubtitles(data)
                append_log("player.subtitle", "embedded enabled")
            elif action == "embedded_off" and sub is not None:
                sub.disableSubtitles()
            elif action == "delay":
                self._sub_delay_ms = max(-10000, min(10000, getattr(self, "_sub_delay_ms", 0) + data))
                try:
                    from ..app_settings import load_settings, save_settings
                except Exception:
                    from app_settings import load_settings, save_settings  # type: ignore
                _st = load_settings(self._data_dir()); _st["sub_delay_ms"] = self._sub_delay_ms
                save_settings(self._data_dir(), _st)
                append_log("player.subtitle", "delay_ms=%d" % self._sub_delay_ms)
                self._sub_preview(); self._reopen_subtitle_menu_soon()
            elif action == "cycle":
                try:
                    from ..app_settings import cycle_sub_setting
                except Exception:
                    from app_settings import cycle_sub_setting  # type: ignore
                cycle_sub_setting(self._data_dir(), data)
                self._sub_preview(); self._reopen_subtitle_menu_soon()
            elif action == "note":
                self._sub_preview(); self._reopen_subtitle_menu_soon()
            elif action == "search":
                self._search_subtitle_online()
            elif action == "cancel_sub":
                self._cancel_subtitle()
        except Exception as exc:  # noqa: BLE001
            log_exception("subtitle choice", exc)

    def _search_subtitle_online(self):
        clean = getattr(self, "_sub_clean_title", "")
        year = getattr(self, "_sub_year", None)
        def work():
            try:
                from ..player.subtitles import SubDLClient
            except ImportError:
                from player.subtitles import SubDLClient  # type: ignore
            lang = getattr(self, "_sub_lang", "ar")
            client = SubDLClient(language=lang)
            results = client.search_subtitles(title=clean, year=year,
                                              languages=lang)
            if not results and year:
                results = client.search_subtitles(title=clean, languages=lang)
            return results
        def done(results, exc):
            if exc is not None or not results:
                append_log("player.subtitle", "search none/failed")
                self.show_seekbar()
                return
            entries = [(str(getattr(r, "name", "") or getattr(r, "title", "")
                            or "ترجمة عربية"), ("dl", r)) for r in results[:10]]
            self._open_sub_choice(self._subtitle_download_choice,
                                  "ترجمات: %s" % clean, entries)
        # بحث في الخلفية دون إيقاف الفيلم
        import threading
        def runner():
            try:
                res = work(); err = None
            except Exception as exc:  # noqa: BLE001
                res, err = None, exc
            try:
                from enigma import eTimer  # type: ignore
                timer = eTimer()
                timer.callback.append(lambda: done(res, err))
                timer.start(0, True)
                self._sub_timer = timer
            except Exception:
                done(res, err)
        threading.Thread(target=runner, daemon=True).start()

    def _subtitle_download_choice(self, choice):
        self._dialog_open = False
        self._sub_menu_screen = None
        if not choice:
            self._sub_current_text = None
            return
        result = choice[1][1]
        append_log("player.subtitle", "download chosen")
        def work():
            try:
                from ..player.subtitles import (SubDLClient, parse_srt_cues,
                                               convert_to_srt,
                                               decode_subtitle_bytes)
            except Exception:
                from player.subtitles import (SubDLClient, parse_srt_cues,  # type: ignore
                                              convert_to_srt,
                                              decode_subtitle_bytes)
            client = SubDLClient(language=getattr(self, "_sub_lang", "ar"))
            import os, tempfile
            out = os.path.join(self._data_dir(), "subtitles")
            os.makedirs(out, exist_ok=True)
            got = client.download_subtitle(result, output_dir=out,
                                           convert_to_srt_format=True)
            best = []
            best_path = None
            for item in got:
                text = None
                if getattr(item, "srt_path", None):
                    with open(item.srt_path, "rb") as fh:
                        text = decode_subtitle_bytes(fh.read())
                elif getattr(item, "data", None):
                    fmt = getattr(getattr(item, "format", None), "value", "srt")
                    text = convert_to_srt(item.data, fmt) if fmt != "srt" else item.data
                cues = parse_srt_cues(text or "")
                if len(cues) > len(best):
                    best = cues
                    best_path = getattr(item, "srt_path", None)
                    if not best_path and text:
                        # لا ملف على القرص: احفظ النص حتى يُتذكّر الاختيار
                        import hashlib
                        name = "choice_%s.srt" % hashlib.sha1(
                            (getattr(self, "_sub_clean_title", "") + str(
                                getattr(self, "_sub_year", ""))).encode(
                                    "utf-8")).hexdigest()[:12]
                        best_path = os.path.join(out, name)
                        with open(best_path, "w", encoding="utf-8") as fh:
                            fh.write(text)
            append_log("player.subtitle",
                       "zip/files=%d chosen_cues=%d" % (len(got), len(best)))
            return best, best_path
        def done(result, exc):
            cues, srt_path = result if isinstance(result, tuple) else (result, None)
            if exc is not None or not cues:
                append_log("player.subtitle", "download failed/empty")
                self._sub_preview_until = _time.monotonic() + 6.0
                self._sub_show_text("تعذّر تنزيل الترجمة أو قراءتها")
                return
            self._sub_cues = cues
            self._sub_current_text = None
            # تذكّر هذا الملف لهذا الفيلم: العودة لاحقاً تشغّله مباشرة
            try:
                from ..player.subtitles import save_subtitle_choice
            except Exception:
                from player.subtitles import save_subtitle_choice  # type: ignore
            if srt_path and save_subtitle_choice(
                    self._data_dir(), getattr(self, "_sub_clean_title", ""),
                    getattr(self, "_sub_year", None),
                    getattr(self, "_sub_lang", "ar"), srt_path):
                self._sub_loaded_for = getattr(self, "_sub_clean_title", "")
                append_log("player.subtitle", "choice saved for film")
            self._apply_sub_style()
            append_log("player.subtitle", "external cues=%d" % len(cues))
            self._sub_preview(6.0)
        import threading
        def runner():
            try: res, err = work(), None
            except Exception as exc: res, err = None, exc
            try:
                from enigma import eTimer  # type: ignore
                timer = eTimer(); timer.callback.append(lambda: done(res, err))
                timer.start(0, True); self._sub_dl_timer = timer
            except Exception:
                done(res, err)
        threading.Thread(target=runner, daemon=True).start()

    def _sub_message(self, text, seconds=2.5):
        """رسالة قصيرة فوق الفيلم بما تغيّر، ثم تعود الترجمة."""
        self._sub_preview_until = _time.monotonic() + seconds
        self._sub_current_text = text
        self._sub_show_text(text)

    def _cancel_subtitle(self):
        """إيقاف ترجمتنا وفك ارتباطها بالفيلم؛ المدمجة تبقى متاحة."""
        item = self.current_playlist_item() if hasattr(self, "_playlist") else None
        raw_name = getattr(item, "name", "") or ""
        try:
            from ..player.subtitles import (clean_film_title,
                                            clear_subtitle_choice)
        except Exception:
            from player.subtitles import (clean_film_title,  # type: ignore
                                          clear_subtitle_choice)
        clean, year = clean_film_title(raw_name)
        removed = clear_subtitle_choice(self._data_dir(), clean, year)
        self._sub_cues = []
        self._sub_loaded_for = raw_name  # لا إعادة تحميل في هذه الجلسة
        append_log("player.subtitle",
                   "cancelled unlinked=%s" % bool(removed))
        self._sub_message("أُلغيت الترجمة وفُكّ ارتباطها بالفيلم", 3.0)

    def _sub_digit(self, digit):
        """أرقام أثناء فيلم/مسلسل: تحكم بالترجمة دون فتح القائمة."""
        size_names = {"small": "صغير", "medium": "متوسط", "large": "كبير",
                      "xlarge": "كبير جداً", "huge": "ضخم",
                      "xhuge": "ضخم جداً"}
        color_names = {"white": "أبيض", "yellow": "أصفر",
                       "green": "أخضر فاتح"}
        try:
            from ..app_settings import (load_settings, save_settings,
                                        cycle_sub_setting, step_sub_setting)
        except Exception:
            from app_settings import (load_settings, save_settings,  # type: ignore
                                      cycle_sub_setting, step_sub_setting)
        try:
            if digit == 5:
                self.show_channel_info()
                return
            if digit == 8:
                self._cancel_subtitle()
                return
            if digit in (4, 6, 0):
                delta = {4: -500, 6: 500, 0: None}[digit]
                self._sub_delay_ms = 0 if delta is None else max(
                    -10000, min(10000, getattr(self, "_sub_delay_ms", 0) + delta))
                st = load_settings(self._data_dir())
                st["sub_delay_ms"] = self._sub_delay_ms
                save_settings(self._data_dir(), st)
                msg = "توقيت الترجمة: %+.1f ثانية" % (self._sub_delay_ms / 1000.0)
            elif digit in (1, 3):
                value = step_sub_setting(self._data_dir(), "sub_size",
                                         -1 if digit == 1 else 1)
                msg = "حجم الترجمة: %s" % size_names.get(value, value)
            elif digit == 2:
                value = cycle_sub_setting(self._data_dir(), "sub_color")
                msg = "لون الترجمة: %s" % color_names.get(value, value)
            elif digit in (7, 9):
                value = step_sub_setting(self._data_dir(), "sub_pos",
                                         -1 if digit == 7 else 1)
                msg = "موضع الترجمة: خطوة %d للأعلى" % int(value)
            else:
                return
            append_log("player.subtitle", "digit=%d %s" % (digit, msg))
            self._apply_sub_style()
            self._sub_message(msg)
        except Exception as exc:  # noqa: BLE001
            log_exception("subtitle digit", exc)

    def show_active_list(self, *args):
        entries = [(item.name, index) for index, item in enumerate(self._playlist)]
        self._show_choice("قنوات المجموعة النشطة", entries)
        return True

    def show_recent_list(self, *args):
        recent = list(reversed(self._playlist[-25:]))
        base = len(self._playlist) - len(recent)
        entries = [(item.name, base + len(recent) - 1 - i)
                   for i, item in enumerate(recent)]
        self._show_choice("سجل المشاهدة", entries)
        return True

    def _choice_made(self, choice):
        self._dialog_open = False
        if not choice:
            return
        index = choice[1]
        if 0 <= index < len(self._playlist):
            self._playlist_index = index - 1
            self.zap_next()


    def show_channel_info(self, *args):
        self._infobar_shown += 1
        if self._is_vod():
            self.show_seekbar()
        item = self._playlist[self._playlist_index] if self._playlist else None
        if item is None:
            text = "قناة"
        else:
            quality = "—"
            for badge in ("4K", "FHD", "UHD", "HD", "SD"):
                if badge in (item.name or "").upper():
                    quality = badge
                    break
            lines = [item.name,
                     "المجموعة: %s" % (item.group or item.category_name or "—"),
                     "الرقم: %s   الجودة: %s" % (item.number or "—", quality)]
            epg = getattr(item, "epg_text", None)
            if epg:
                lines.append(epg)
            text = "\n".join(lines)
        try:
            from Screens.MessageBox import MessageBox
            self._dialog_until = _time.monotonic() + 6.5
            self.session.open(MessageBox, text, MessageBox.TYPE_INFO, timeout=6)
        except Exception as exc:
            log_exception("channel info", exc)
            self.show_infobar()
        return True

    def show_infobar(self) -> bool:
        self._infobar_shown += 1
        if self._is_vod():
            self.show_seekbar()
        for name in ("doShow", "showInfobar", "toggleShow"):
            fn = getattr(super(), name, None) if MOVIEPLAYER_AVAILABLE else None
            if callable(fn):
                try:
                    fn()
                    return True
                except Exception as exc:  # noqa: BLE001 - جرّب التالي
                    log_exception("ChannelPlayer show infobar %s" % name, exc)
        show = getattr(super(), "show", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(show):
            try:
                show()
                return True
            except Exception as exc:  # noqa: BLE001
                log_exception("ChannelPlayer show", exc)
        return False

    def close_player(self) -> Any:
        """EXIT: حفظ الاستئناف ثم إغلاق المشغّل والرجوع للقائمة."""
        if self._player_closed:
            return None
        self._player_closing = True
        self._save_resume()
        self._zap_seq += 1  # إبطال أي zap معلّق
        self._zap_target = None
        append_log("player.close", "index=%d" % self._playlist_index)
        close = getattr(super(), "close", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(close):
            return close()
        self._player_closed = True
        return None

    def _cleanup_player(self) -> None:
        self._player_closed = True
        try:
            if self._seekbar_timer is not None:
                self._seekbar_timer.stop()
        except Exception as exc:  # noqa: BLE001
            log_exception("seekbar timer stop", exc)
        self._seekbar_set_visible(False)
        self._sub_set_visible(False)
        self._unbind_raw_zap_keys()
        self._zap_seq += 1
        self._zap_target = None

    def doClose(self, *retval: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        self._cleanup_player()
        do_close = getattr(super(), "doClose", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(do_close):
            return do_close(*retval)
        return None

    def _save_resume(self) -> None:
        if callable(self._on_save_resume):
            try:
                self._on_save_resume()
            except Exception as exc:  # noqa: BLE001 - الحفظ لا يكسر الخروج
                log_exception("ChannelPlayer save resume", exc)

    # ------------------------------------------------------------------
    # التنقّل بين العناصر
    # ------------------------------------------------------------------
    @property
    def playlist_index(self) -> int:
        return self._playlist_index

    def current_playlist_item(self) -> Optional[Any]:
        if 0 <= self._playlist_index < len(self._playlist):
            return self._playlist[self._playlist_index]
        return None

    def zap_next(self, source: str = "actionmap") -> Any:
        # ازدواج: نفس الضغطة نُفّذت خاماً قبل لحظة
        if source != "raw" and self._raw_zap_recent(1):
            return None
        return self._zap(1, source=source)

    def zap_previous(self, source: str = "actionmap") -> Any:
        if source != "raw" and self._raw_zap_recent(-1):
            return None
        return self._zap(-1, source=source)

    def _zap(self, delta: int, source: str = 'actionmap') -> Any:
        if self._player_closed or not self._playlist:
            return None
        # ازدواج مؤكد من سجل الجهاز: الضغطة الواحدة تصل عبر مسارين
        # (ActionMap + تجاوز InfoBar) بفارق أجزاء من الثانية فتقفز قناتين.
        import time as _time
        now = _time.monotonic()
        if (delta == getattr(self, "_last_zap_delta", 0)
                and source != getattr(self, "_last_zap_source", "")
                and now - getattr(self, "_last_zap_at", 0.0) < 0.08):
            return None
        self._last_zap_at = now
        self._last_zap_delta = delta
        self._last_zap_source = source
        if len(self._playlist) == 1:
            self.show_infobar()
            return self.current_playlist_item()
        base = self._zap_target if self._zap_target is not None else self._playlist_index
        target = (base + delta) % len(self._playlist)
        self._zap_target = target
        self._zap_seq += 1
        seq = self._zap_seq
        item = self._playlist[target]
        append_log("player.zap", "delta=%+d index %d->%d rows=%d" % (
            delta, self._playlist_index, target, len(self._playlist)))
        # حفظ استئناف العنصر الحالي قبل التبديل (الموضع ما زال له)
        if target != self._playlist_index:
            self._save_resume()
        if not callable(self._zap_resolver):
            self._zap_target = None
            return None

        def on_done(playback: Any, exc: Optional[BaseException]) -> None:
            # يُسلَّم على خيط الواجهة عبر MediaScreen؛ الأحدث يفوز
            if seq != self._zap_seq or self._player_closed:
                return
            self._zap_target = None
            if exc is not None or playback is None:
                self._last_zap_error = redact_text(str(exc)) if exc else "تعذّر حلّ الرابط"
                log_exception("ChannelPlayer zap resolve",
                              exc if isinstance(exc, Exception) else None)
                self.show_infobar()  # نبقى على القناة الحالية، لا تعليق
                return
            if self._play_playback(playback, item, target):
                self._playlist_index = target
                self._last_zap_error = None
                if callable(self._on_index_changed):
                    try:
                        self._on_index_changed(target, item, playback)
                    except Exception as cb_exc:  # noqa: BLE001
                        log_exception("ChannelPlayer index sync", cb_exc)
                self.show_infobar()

        try:
            self._zap_resolver(item, on_done)
        except Exception as exc:  # noqa: BLE001
            self._zap_target = None
            self._last_zap_error = redact_text(str(exc))
            log_exception("ChannelPlayer zap resolver call", exc)
        return item

    def _play_playback(self, playback: Any, item: Any, target_index: int = -1) -> bool:
        """تشغيل خدمة جديدة داخل المشغّل؛ لا خدمة غير صالحة لطبقة C++."""
        session = getattr(self, "session", None)
        nav = getattr(session, "nav", None) if session is not None else None
        if nav is None or not callable(getattr(nav, "playService", None)):
            return False
        url = (getattr(playback, "url", "") or "").strip()
        scheme = url.split(":", 1)[0].lower() if ":" in url else ""
        if scheme not in _VALID_SCHEMES:
            self._last_zap_error = "رابط بث غير صالح"
            return False
        try:
            from enigma import eServiceReference  # type: ignore
            ref = eServiceReference(playback.service_reference)
            valid = getattr(ref, "valid", None)
            if callable(valid) and not valid():
                raise ValueError("مرجع خدمة غير صالح")
        except Exception as exc:  # noqa: BLE001
            self._last_zap_error = redact_text(str(exc))
            log_exception("ChannelPlayer eServiceReference", exc)
            return False
        try:
            nav.playService(ref)
        except Exception as exc:  # noqa: BLE001
            self._last_zap_error = redact_text(str(exc))
            log_exception("ChannelPlayer playService", exc)
            return False
        self.serviceref = ref
        set_title = getattr(self, "setTitle", None)
        if callable(set_title):
            try:
                set_title(getattr(item, "name", "") or "")
            except Exception as exc:  # noqa: BLE001
                log_exception("ChannelPlayer setTitle", exc)
        append_log("player.zap.play", "index=%d" % target_index)
        return True


__all__ = ["ChannelPlayerScreen", "MOVIEPLAYER_AVAILABLE"]
