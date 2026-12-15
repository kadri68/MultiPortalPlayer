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
      <eLabel position="110,930" size="1700,110" backgroundColor="#101820" zPosition="10" />
      <widget name="seekLabel" position="140,940" size="1640,46" font="Regular;36" foregroundColor="#ffffff" backgroundColor="#101820" halign="center" valign="center" zPosition="11" transparent="1" />
      <widget name="seekBar" position="140,996" size="1640,20" backgroundColor="#3a4652" foregroundColor="#37c978" borderWidth="1" borderColor="#ffffff" zPosition="11" />
    </screen>
    """

    def __init__(self, session=None, on_key=None):
        self._on_key = on_key
        try:
            from Components.Label import Label  # type: ignore
            from Components.ProgressBar import ProgressBar  # type: ignore
            self["seekLabel"] = Label("")
            self["seekBar"] = ProgressBar()
        except Exception as exc:  # noqa: BLE001
            log_exception("SeekbarOverlay components", exc)
        if MOVIEPLAYER_AVAILABLE:
            super().__init__(session)
            try:
                from Components.ActionMap import ActionMap  # type: ignore
                self["seekActions"] = ActionMap(
                    ["OkCancelActions", "DirectionActions",
                     "InfobarShowHideActions"],
                    {"cancel": lambda: self._key("exit"),
                     "exit": lambda: self._key("exit"),
                     "back": lambda: self._key("exit"),
                     "right": lambda: self._key("right"),
                     "left": lambda: self._key("left"),
                     "ok": lambda: self._key("ok"),
                     "info": lambda: self._key("ok")}, prio=-10)
            except Exception as exc:  # noqa: BLE001
                log_exception("SeekbarOverlay actions", exc)
        else:
            self.session = session

    def _key(self, name):
        if callable(self._on_key):
            self._on_key(name)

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
        }
        try:
            self["mppPlayerActions"] = ActionMap(
                ["InfobarChannelSelection", "DirectionActions",
                 "OkCancelActions", "InfobarShowHideActions",
                 "InfobarMovieSelectionActions", "MoviePlayerActions"],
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

    def _on_raw_key(self, key: Any, flag: Any = 0, *args: Any) -> int:
        """callback eActionMap: 1=handled؛ left/right لا تُعترض (seek)."""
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
        result = None
        super_exec = getattr(super(), "execBegin", None) if MOVIEPLAYER_AVAILABLE else None
        if callable(super_exec):
            result = super_exec(*args)
        if not getattr(self, "_player_closed", False):
            self._bind_raw_zap_keys()
            if self._is_vod():
                self.show_seekbar()
        return result

    def execEnd(self, *args: Any) -> Any:  # noqa: N802 - واجهة Enigma2
        # حوار فوق المشغّل (صوت/ترجمة) يحتاج up/down لنفسه
        self._unbind_raw_zap_keys()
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
            self._seekbar_set_visible(False)
            from enigma import eTimer  # type: ignore
            self._seekbar_timer = eTimer()
            self._seekbar_timer.callback.append(self._seekbar_tick)
            self._seekbar_timer.start(1000, False)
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
        if getattr(self, "_player_closed", False):
            return
        if not self._is_vod():
            self._seekbar_set_visible(False)
            return
        if _time.monotonic() > getattr(self, "_seekbar_until", 0.0):
            self._seekbar_set_visible(False)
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
            pos, length = length, pos  # بعض الخدمات تعيد القيمتين معكوستين
        try:
            if pos is not None and length:
                pct = max(0, min(100, int(pos * 100 / length)))
                text = "%s / %s  (%d%%)   ◀ ▶ تقديم/تأخير" % (
                    self._fmt_time(pos), self._fmt_time(length), pct)
            elif pos is not None:
                pct = 0
                text = "%s   ◀ ▶ تقديم/تأخير" % self._fmt_time(pos)
            else:
                pct = 0
                text = "◀ ▶ تقديم/تأخير"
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
        if name == "exit":
            self._close_seekbar_overlay()
            self.close_player()
        elif name == "right":
            self.seek_relative(1)
        elif name == "left":
            self.seek_relative(-1)
        elif name == "ok":
            self.show_seekbar()

    def show_seekbar(self, seconds: float = 6.0) -> None:
        if not self._is_vod():
            return
        self._seekbar_until = _time.monotonic() + seconds
        if getattr(self, "_seekbar_overlay", None) is None and MOVIEPLAYER_AVAILABLE:
            try:
                self._seekbar_overlay = self.session.open(
                    SeekbarOverlayScreen, self._seekbar_overlay_key)
            except Exception:  # noqa: BLE001
                self._seekbar_overlay = None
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
