# -*- coding: utf-8 -*-
"""محاكاة Enigma2 بوحدات وهمية في عملية منفصلة لكل سيناريو.

الحقن في `sys.modules` داخل عملية فرعية يمنع تلوث بقية الاختبارات
(التي تفترض غياب enigma). تغطي فتح/إغلاق الشاشات، MoviePlayer،
الخروج أثناء التحميل، callbacks بعد الإغلاق، الأزرار، القوائم
الفارغة، أخطاء المزوّد المنقّحة، OK المتكرر، غياب nav/MoviePlayer،
وحدود السجل.
"""
import os
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = r'''
# -*- coding: utf-8 -*-
import os, sys, tempfile, types
scenario = sys.argv[1]
root = sys.argv[2]
sys.path.insert(0, os.path.dirname(root))
sys.path.insert(0, root)
DATA = tempfile.mkdtemp(prefix="mpp-sim-data-")
LOG = os.path.join(tempfile.mkdtemp(prefix="mpp-sim-log-"), "error.log")
os.environ["MULTIPORTALPLAYER_DATA_DIR"] = DATA
os.environ["MULTIPORTALPLAYER_ERROR_LOG"] = LOG
SECRET = "sim-secret-123"

# ---------------- وحدات Enigma2 الوهمية ----------------

class eServiceReference:
    def __init__(self, value=""): self.value = str(value)
    def __str__(self): return self.value
    def toString(self): return self.value
    def getPath(self): return self.value
    def valid(self): return self.value.startswith(("4097:", "5001:", "5002:", "1:"))

class _TimeoutNoConnect:
    # OpenATV الحقيقي: eTimer.timeout لا يملك connect إطلاقاً
    pass

class eTimer:
    instances = []
    def __init__(self):
        self.callback = []; self.timeout = _TimeoutNoConnect()
        self.stopped = False; self.started = []
        eTimer.instances.append(self)
    def start(self, ms, single=False):
        self.started.append((ms, single)); self.single = single; self.stopped = False
    def stop(self): self.stopped = True
    def fire(self):
        if not self.stopped:
            if getattr(self, "single", False): self.stopped = True  # single-shot حقيقي
            for fn in list(self.callback): fn()

def fire_timers():
    for t in list(eTimer.instances): t.fire()

class Screen(dict):
    # Enigma2 الحقيقي: Screen ترث dict، وdeleteGUIScreen يستدعي
    # self.items() — أي خاصية items قائمة تظلّلها وتُسقط الخروج
    # بـTypeError: 'list' object is not callable (مؤكد من سجل الجهاز).
    def __init__(self, session=None, *args, **kwargs):
        dict.__init__(self)
        self.session = session; self.closed_count = 0; self.hidden = False
        self.title = ""; self.sources = {}; self.renderer = {}
        self.onClose = []; self.onLayoutFinish = []
        self.onExecBegin = []; self.onExecEnd = []
        self.skinName = None; self.skin = None; self.skin_path = None
        self.destroyed_components = []
    defer_close = False
    def close(self, *retval):
        # مسار AnimationSetup.screenDoClose -> Screen.doClose؛ قد يؤجَّل
        if type(self).defer_close and self.session is not None:
            self.session._pending_close.append((self, retval)); return
        self.doClose(*retval)
        if self.session is not None:
            self.session._dialog_closed(self)
    def execBegin(self):
        for val in list(self.values()):
            fn = getattr(val, "execBegin", None)
            if callable(fn): fn()
            elif isinstance(val, ActionMap): val.setEnabled(True)
        for fn in list(self.onExecBegin): fn()
    def execEnd(self):
        for val in list(self.values()):
            fn = getattr(val, "execEnd", None)
            if callable(fn): fn()
            elif isinstance(val, ActionMap): val.setEnabled(False)
        for fn in list(self.onExecEnd): fn()
    def doClose(self, *retval):
        self.closed_count += 1
        for fn in list(self.onClose): fn()
        self.deleteGUIScreen()
    def deleteGUIScreen(self):
        for name, val in list(self.items()):
            destroy = getattr(val, "destroy", None)
            if callable(destroy): destroy()
            self.destroyed_components.append(name)
        for val in list(self.renderer.values()):
            destroy = getattr(val, "destroy", None)
            if callable(destroy): destroy()
        self.renderer = {}; self.sources = {}
        dict.clear(self)
    def hide(self): self.hidden = True
    def show(self): self.hidden = False
    def setTitle(self, title): self.title = title

class eActionMap:
    # eActionMap الحقيقي: bindAction(context, prio, callback) باعتراض
    # خام قبل خرائط السياقات؛ callback(key, flag) يعيد 1 handled فيتوقف
    # التمرير، و0 يعني اتركه لغيرك. prio الأقل يُعالج أولاً.
    _instance = None
    def __init__(self):
        self.bindings = []  # (context, prio, callback)
    @classmethod
    def getInstance(cls):
        if cls._instance is None: cls._instance = cls()
        return cls._instance
    def bindAction(self, context, prio, callback):
        self.bindings.append((context, prio, callback))
    def unbindAction(self, context, callback):
        self.bindings = [b for b in self.bindings
                         if not (b[0] == context and b[2] == callback)]
    def dispatch(self, key, flag=0):
        for context, prio, callback in sorted(self.bindings, key=lambda b: b[1]):
            if callback(key, flag):
                return 1
        return 0

class ActionMap:
    def __init__(self, contexts, actions, prio=0):
        self.contexts = list(contexts); self.actions = dict(actions)
        self.prio = prio; self.enabled = True; self.destroyed = False
    def setEnabled(self, value): self.enabled = bool(value)
    def execBegin(self): self.enabled = True
    def execEnd(self): self.enabled = False
    def destroy(self): self.destroyed = True

class MenuList:
    # broken=True يحاكي عطل الجهاز 1.2.0: up/down بلا أثر
    # وgetCurrentIndex يعيد 0 دائماً، فلا يُدخل إلا العنصر الأول
    # إن اعتمد الكود على تحديد MenuList الداخلي وحده.
    broken = False
    def __init__(self, items=None):
        self.list = list(items or []); self.index = 0; self.set_calls = 0
        self.selection_enabled = None
        outer = self
        class _Instance:
            def setSelectionEnable(self, value): outer.selection_enabled = bool(value)
            def moveSelectionTo(self, index): outer.index = index
        self.instance = _Instance()
    def setSelectionEnable(self, value): self.selection_enabled = bool(value)
    def setList(self, items):
        self.list = list(items); self.set_calls += 1; self.index = 0
    def getCurrentIndex(self): return 0 if MenuList.broken else self.index
    def moveToIndex(self, index): self.index = max(0, min(index, max(0, len(self.list)-1)))
    def up(self):
        if not MenuList.broken: self.index = max(0, self.index - 1)
    def down(self):
        if not MenuList.broken:
            self.index = min(max(0, len(self.list) - 1), self.index + 1)
    def pageUp(self):
        if not MenuList.broken: self.index = max(0, self.index - 10)
    def pageDown(self):
        if not MenuList.broken:
            self.index = min(max(0, len(self.list) - 1), self.index + 10)
    def destroy(self): self.destroyed = True
    # لا left/right عمداً: يجب أن يسقط الكود إلى pageUp/pageDown

class Label:
    def __init__(self, text=""): self.text = text; self.destroyed = False
    def setText(self, text): self.text = text
    def destroy(self): self.destroyed = True

class Pixmap:
    def __init__(self): self.destroyed = False
    def destroy(self): self.destroyed = True

class MessageBox(Screen):
    TYPE_INFO = 1; TYPE_ERROR = 0
    def __init__(self, session=None, text="", msg_type=1, *a, **k):
        Screen.__init__(self, session); self.text = text; self.msg_type = msg_type

class VirtualKeyBoard(Screen):
    def __init__(self, session=None, title="", text="", *a, **k):
        Screen.__init__(self, session); self.title = title; self.text = text

class MoviePlayer(Screen):
    # InfoBar الحقيقي: خرائط افتراضية prio=0 تربط طرقاً عبر
    # getattr(self,...)؛ up/down يفتحان قائمة قنوات الجهاز.
    instances = []
    def __init__(self, session=None, serviceref=None, *a, **k):
        Screen.__init__(self, session); self.serviceref = serviceref
        self["ChannelSelectActions"] = ActionMap(
            ["InfobarChannelSelection"],
            {"switchChannelUp": self.switchChannelUp,
             "switchChannelDown": self.switchChannelDown,
             "switchChannelList": self.switchChannelList}, prio=0)
        self["DirectionActions"] = ActionMap(
            ["DirectionActions"],
            # على الجهاز up/down لخدمة 4097 فتحا Movie Selection
            {"up": self.showMovies, "down": self.showMovies,
             "left": lambda: setattr(self, "seeked", "left"),
             "right": lambda: setattr(self, "seeked", "right")}, prio=0)
        self["MovieSelectionActions"] = ActionMap(
            ["InfobarMovieSelectionActions", "MoviePlayerActions"],
            {"showMovies": self.showMovies,
             "showMovieSelection": self.showMovieSelection}, prio=0)
        self["OkCancelActions"] = ActionMap(
            ["OkCancelActions"],
            {"ok": self.switchChannelList, "cancel": self.leavePlayer}, prio=0)
        MoviePlayer.instances.append(self)
        if session is not None and getattr(session, "nav", None) is not None:
            session.nav.playService(serviceref)
    def switchChannelUp(self): self.session.service_list_opened += 1
    def switchChannelDown(self): self.session.service_list_opened += 1
    def switchChannelList(self): self.session.service_list_opened += 1
    def showMovies(self): self.session.movie_selection_opened += 1
    def showMovieSelection(self): self.session.movie_selection_opened += 1
    def openMovieList(self): self.session.movie_selection_opened += 1
    def leavePlayer(self): self.close()
    def close(self, *retval):
        Screen.close(self, *retval)
        if self.session is not None:
            self.session._movieplayer_closed(self)

def _mod(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items(): setattr(m, k, v)
    sys.modules[name] = m
    return m

_mod("enigma", eServiceReference=eServiceReference, eTimer=eTimer, eActionMap=eActionMap)
screens_pkg = _mod("Screens"); screens_pkg.__path__ = []
_mod("Screens.Screen", Screen=Screen)
_mod("Screens.MessageBox", MessageBox=MessageBox)
_mod("Screens.VirtualKeyBoard", VirtualKeyBoard=VirtualKeyBoard)
if scenario == "fallback_no_movieplayer":
    _mod("Screens.InfoBar")  # بلا MoviePlayer عمداً
else:
    _mod("Screens.InfoBar", MoviePlayer=MoviePlayer)
comp_pkg = _mod("Components"); comp_pkg.__path__ = []
_mod("Components.ActionMap", ActionMap=ActionMap)
_mod("Components.MenuList", MenuList=MenuList)
_mod("Components.Label", Label=Label)
_mod("Components.Pixmap", Pixmap=Pixmap)

# ---------------- جلسة/نافيقيشن وهمية ----------------
class Seekable:
    def __init__(self, nav): self.nav = nav
    def seekTo(self, pts): self.nav.seek_calls.append(pts)
    def getPlayPosition(self): return (0, 120 * 90000)
class Service:
    def __init__(self, nav): self.nav = nav
    def seek(self): return Seekable(self.nav)
class Nav:
    def __init__(self):
        self.current = eServiceReference("1:0:1:0:0:0:0:0:0:0::Previous Channel")
        self.previous = self.current; self.played = []; self.stopped = 0; self.seek_calls = []
    def getCurrentlyPlayingServiceReference(self): return self.current
    def playService(self, ref): self.current = ref; self.played.append(ref)
    def stopService(self): self.current = None; self.stopped += 1
    def getCurrentService(self): return Service(self) if self.current is not None else None

class Session:
    def __init__(self, with_nav=True):
        self.nav = Nav() if with_nav else None
        self.opened = []; self.callbacks = {}; self.dialog_stack = []
        self._pending_close = []; self.service_list_opened = 0; self.movie_selection_opened = 0
    def _push(self, inst):
        if self.dialog_stack: self.dialog_stack[-1].execEnd()
        self.dialog_stack.append(inst); inst.execBegin(); return inst
    def _dialog_closed(self, inst):
        if inst in self.dialog_stack:
            self.dialog_stack.remove(inst)
            if self.dialog_stack: self.dialog_stack[-1].execBegin()
    def process_delay(self):
        pending, self._pending_close = self._pending_close, []
        for inst, retval in pending:
            inst.doClose(*retval); self._dialog_closed(inst)
    def open(self, cls, *args, **kwargs):
        inst = cls(self, *args, **kwargs); self.opened.append(inst)
        return self._push(inst)
    def openWithCallback(self, callback, cls, *args, **kwargs):
        # بعض صور OpenATV لا تقبل kwargs هنا؛ تمريرها كان يُسقط
        # فتح ChannelPlayerScreen لـMoviePlayer القياسي على الجهاز
        if kwargs:
            raise TypeError("openWithCallback() got unexpected keyword arguments")
        inst = cls(self, *args); self.opened.append(inst)
        self.callbacks[id(inst)] = callback; return self._push(inst)
    def _movieplayer_closed(self, player):
        cb = self.callbacks.pop(id(player), None)
        if cb: cb()

SYNC = lambda fn: fn()
class Manual:
    def __init__(self): self.jobs = []
    def __call__(self, fn): self.jobs.append(fn)
    def run_all(self):
        jobs, self.jobs = self.jobs, []
        for j in jobs: j()

from MultiPortalPlayer.models import Source, SourceType
from MultiPortalPlayer.storage import Storage
from MultiPortalPlayer.player.resume import ResumeManager, key_for_media_item
from MultiPortalPlayer.providers.media import Category, Episode, MediaItem, MediaKind, Season, Series
from MultiPortalPlayer.ui.portals_screen import PortalScreen
from MultiPortalPlayer.ui.media_screen import MediaScreen
from MultiPortalPlayer.ui.subtitles_screen import SubtitlesScreen
from MultiPortalPlayer.ui.about_screen import AboutScreen
from MultiPortalPlayer.ui.settings_screen import SettingsScreen
import MultiPortalPlayer.ui.media_screen as media_module
from MultiPortalPlayer.ui import crash_logger

def check(cond, msg):
    if not cond: raise AssertionError(msg)

def channel():
    return MediaItem(id="1", name="الجزيرة: مباشر", kind=MediaKind.LIVE, group="News",
                     stream_url="https://cdn.example:8443/hls/live.m3u8?token=abc&exp=9",
                     headers={"User-Agent": "UA Agent"})

class FakeProvider:
    provider_type = "xtream"
    def __init__(self, fail=False): self.fail = fail; self.calls = []
    def authenticate(self):
        if self.fail:
            raise RuntimeError("auth http://h/player_api.php?username=u&password=" + SECRET)
        return True
    def live_categories(self): return [Category(id="10", name="News", kind=MediaKind.LIVE)]
    def vod_categories(self): return [Category(id="20", name="Drama", kind=MediaKind.MOVIE)]
    def series_categories(self): return [Category(id="30", name="Shows", kind=MediaKind.SERIES)]
    def live_streams(self, category_id=None):
        return [MediaItem(id="1", name="News One", kind=MediaKind.LIVE, category_id="10",
                          stream_url="http://h/live/u/" + SECRET + "/1.ts")]
    def vod_streams(self, category_id=None):
        return [MediaItem(id="5", name="Film", kind=MediaKind.MOVIE, category_id="20",
                          stream_url="http://h/movie/u/" + SECRET + "/5.mp4")]
    def series(self, category_id=None):
        return [MediaItem(id="7", name="Show", kind=MediaKind.SERIES, stream_id="7", category_id="30")]
    def series_info(self, sid):
        return Series(id=str(sid), name="Show", seasons=[Season(number=1, episodes=[
            Episode(id="71", title="Pilot", season=1, episode=1, stream_id="71",
                    stream_url="http://h/series/u/" + SECRET + "/71.mp4")])])

def press(screen, key):
    if "actions" not in screen:
        # شاشة مدمّرة بعد الإغلاق (deleteGUIScreen): الريموت يذهب لغيرها؛
        # نتحقق فقط أن handler الإغلاق نفسه idempotent بلا انهيار
        result = getattr(screen, "key_" + key)()
        fire_timers()
        return result
    actions = screen["actions"]
    check("OkCancelActions" in actions.contexts, "cancel context missing")
    result = actions.actions[key]()
    fire_timers()  # eTimer الحقيقي يسلّم callbacks لخيط الواجهة فوراً تقريباً
    return result

_PLAYER_KEYS = {
    "up": ["up", "switchChannelList"], "down": ["down", "switchChannelList"],
    "channelup": ["switchChannelUp", "zapUp"], "channeldown": ["switchChannelDown", "zapDown"],
    "ok": ["ok"], "info": ["info"], "cancel": ["cancel"],
    "left": ["left"], "right": ["right"],
    "movie": ["showMovies", "showMovieSelection"],
}
def press_player(player, key):
    # محاكاة eActionMap: الخريطة المفعّلة ذات الأولوية الأقل تفوز
    candidates = []
    for name, val in list(player.items()):
        if isinstance(val, ActionMap) and val.enabled:
            for action in _PLAYER_KEYS[key]:
                if action in val.actions:
                    candidates.append((val.prio, val.actions[action])); break
    check(candidates, "no actionmap handles player key %s" % key)
    candidates.sort(key=lambda c: c[0])
    result = candidates[0][1]()
    fire_timers()
    return result

# ---------------- السيناريوهات ----------------
def sc_screens_all_buttons():
    session = Session(); storage = Storage(DATA)
    media_module.MediaScreen._load_m3u_items = lambda self: [channel(),
        MediaItem(id="2", name="Second", kind=MediaKind.LIVE, group="Sport",
                  stream_url="http://h/2.ts")]
    portal = PortalScreen(session=session, data_dir=DATA, storage=storage,
                          sources=[Source(name="M3U", type=SourceType.M3U, url="http://h/list.m3u", id="m")],
                          executor=SYNC)
    for key in ("down", "up", "right", "left", "info", "red", "yellow", "green"):
        press(portal, key)
    press(portal, "ok")
    media = [x for x in session.opened if isinstance(x, MediaScreen)][-1]
    check(media.model["count"] == 2, "media items %r" % media.model)
    lst = media["list"]; lst.index = 0
    press(media, "down"); check(lst.index == 1, "down index")
    press(media, "up"); check(lst.index == 0, "up index")
    press(media, "right"); press(media, "left")  # pageDown/pageUp fallback
    for key in ("info", "red", "yellow", "green", "green", "green", "blue", "menu"):
        press(media, key)
    subs = [x for x in session.opened if isinstance(x, SubtitlesScreen)][-1]
    about = [x for x in session.opened if isinstance(x, SettingsScreen)][-1]
    for scr in (subs, about):
        for key in ("ok", "red", "green", "yellow", "blue", "menu", "info",
                    "up", "down", "left", "right"):
            press(scr, key)
        actions_before = scr["actions"]
        press(scr, "cancel"); press(scr, "cancel")
        check(scr.closed_count == 1, "closed once %s" % type(scr).__name__)
        check(not actions_before.enabled, "actionmap disabled after close")
        check(actions_before.destroyed, "components destroyed on close")
    press(portal, "blue"); press(portal, "menu")
    for scr in (media, portal):
        press(scr, "cancel"); press(scr, "cancel")
        check(scr.closed_count == 1, "closed once %s" % type(scr).__name__)
    # قوائم فارغة: كل الأزرار بلا انهيار
    empty_media = MediaScreen(session=session, items=[], storage=storage, executor=SYNC)
    empty_portal = PortalScreen(session=session, data_dir=DATA, storage=storage, sources=[])
    for scr in (empty_media, empty_portal):
        for key in ("ok", "red", "green", "yellow", "blue", "menu", "info",
                    "up", "down", "left", "right"):
            press(scr, key)
        press(scr, "cancel"); press(scr, "cancel")
        check(scr.closed_count == 1, "empty closed once")

def sc_m3u_movieplayer():
    session = Session(); storage = Storage(DATA)
    item = channel()
    rm = ResumeManager(storage)
    rm.save(key_for_media_item(item), 120.0, duration_seconds=3600.0,
            name=item.name, kind="live", force=True)
    media = MediaScreen(session=session, items=[item], storage=storage,
                        resume_manager=rm, executor=SYNC)
    media.key_ok(); fire_timers(); media.key_ok(); fire_timers()  # OK متكرر: مشغّل واحد فقط
    check(len(MoviePlayer.instances) == 1, "one movieplayer %d" % len(MoviePlayer.instances))
    player = MoviePlayer.instances[0]
    ref = str(player.serviceref)
    check(ref.startswith("4097:0:1:0:0:0:0:0:0:0:https%3a//cdn.example%3a8443/hls/live.m3u8?token=abc&exp=9:"),
          "ref format: " + ref)
    check(ref.endswith("الجزيرة  مباشر"), "ref name: " + ref)
    check("%2F" not in ref, "url not fully encoded")
    check(str(session.nav.current) == ref, "nav playing ref")
    check(not media.hidden and media.closed_count == 0, "media stays under player")
    fire_timers()  # seek الاستئناف بعد الفتح
    check(session.nav.seek_calls and session.nav.seek_calls[-1] == 120 * 90000,
          "seek applied %r" % session.nav.seek_calls)
    player.close()  # EXIT القياسي داخل المشغّل
    check(str(session.nav.current) == str(session.nav.previous), "previous restored")
    check(media.closed_count == 0 and media.model["count"] == 1, "back to channel list")
    media.key_ok(); fire_timers()
    check(len(MoviePlayer.instances) == 2, "play again after player close")
    MoviePlayer.instances[1].close()
    media.key_cancel(); media.key_cancel()
    check(media.closed_count == 1, "media closed once")

def sc_exit_during_load():
    session = Session(); manual = Manual()
    src = Source(name="X", type=SourceType.XTREAM, url="http://h", username="u",
                 password=SECRET, id="x")
    media = MediaScreen(session=session, source=src,
                        provider_factory=lambda s: FakeProvider(), executor=manual)
    check(media.model["loading"], "loading state")
    before_items = list(media._list_rows); before_model = dict(media.model)
    media.key_cancel(); media.key_cancel()
    check(media.closed_count == 1, "closed during load")
    manual.run_all(); fire_timers()  # callback يصل بعد الإغلاق
    check(media._list_rows == before_items, "no refresh after close")
    check(media.model.get("count") == before_model.get("count"), "model untouched")
    check(not [x for x in session.opened if isinstance(x, MessageBox)], "no message after close")
    check(all(t.stopped or not t.started for t in eTimer.instances), "timers stopped")
    # callback تشغيل بعد الإغلاق لا يشغّل شيئاً
    manual2 = Manual(); session2 = Session()
    media2 = MediaScreen(session=session2, items=[channel()], executor=manual2)
    media2.key_ok(); media2.key_ok()
    check(len(manual2.jobs) == 1, "rapid ok one job")
    media2.key_cancel(); manual2.run_all(); fire_timers()
    check(not MoviePlayer.instances, "no player after close")
    check(str(session2.nav.current) == str(session2.nav.previous), "nav untouched")

def sc_series_tabs_categories():
    session = Session(); storage = Storage(DATA)
    src = Source(name="X", type=SourceType.XTREAM, url="http://h", username="u",
                 password=SECRET, id="x")
    media = MediaScreen(session=session, source=src, provider=FakeProvider(),
                        storage=storage, executor=SYNC)
    fire_timers()
    check(media.model["count"] == 1, "live loaded")
    media.key_yellow(); fire_timers(); check(media.model["category"]["name"] == "News", "category cycle")
    media.key_yellow(); fire_timers(); check(media.model["category"] is None, "category all")
    media.key_green(); fire_timers(); check(media.active_tab == "movies" and media.model["count"] == 1, "movies tab")
    media.key_green(); fire_timers(); check(media.active_tab == "series", "series tab")
    media.key_ok(); fire_timers()
    check(media.model["mode"] == "episodes" and media.model["count"] == 1, "episodes")
    media.key_ok(); fire_timers()
    check(len(MoviePlayer.instances) == 1, "episode player")
    MoviePlayer.instances[0].close()
    media.key_cancel()
    check(media.model["mode"] == "list" and media.closed_count == 0, "cancel back to series")
    media.key_cancel(); check(media.closed_count == 1, "cancel closes")

def sc_provider_error_and_no_nav():
    session = Session()
    src = Source(name="X", type=SourceType.XTREAM, url="http://h", username="u",
                 password=SECRET, id="x")
    media = MediaScreen(session=session, source=src,
                        provider_factory=lambda s: FakeProvider(fail=True), executor=SYNC)
    fire_timers()
    check(media.model["error"] and SECRET not in media.model["error"], "redacted error")
    check(SECRET not in str(media._list_rows), "redacted items")
    media.key_ok()  # رسالة خطأ منقّحة
    boxes = [x for x in session.opened if isinstance(x, MessageBox)]
    check(boxes and SECRET not in boxes[-1].text, "redacted messagebox")
    media.key_cancel()
    # بلا nav: لا انهيار
    session2 = Session(with_nav=False)
    media2 = MediaScreen(session=session2, items=[channel()], executor=SYNC)
    pb = media2.key_ok(); fire_timers(); pb = media2.last_playback
    check(pb is not None and pb.extra.get("player") == "none", "no-nav playback")
    media2.key_cancel(); check(media2.closed_count == 1, "no-nav close")
    # رابط بمخطط غير صالح لا يصل لطبقة C++ أبداً
    session3 = Session()
    bad = MediaItem(id="9", name="Bad", kind=MediaKind.LIVE, stream_url="file:///etc/passwd")
    media3 = MediaScreen(session=session3, items=[bad], executor=SYNC)
    media3.key_ok(); fire_timers()
    check(not MoviePlayer.instances, "invalid scheme no player")
    check(str(session3.nav.current) == str(session3.nav.previous), "invalid scheme nav untouched")
    check(media3.error, "invalid scheme error shown")
    media3.key_cancel()

def sc_fallback_no_movieplayer():
    session = Session(); storage = Storage(DATA)
    portal = PortalScreen(session=session, data_dir=DATA, storage=storage,
                          sources=[Source(name="M", type=SourceType.M3U, url="http://h/l.m3u", id="m")])
    media = MediaScreen(session=session, items=[channel()], storage=storage, executor=SYNC)
    media.key_ok(); fire_timers()
    check(media._fallback_playing and media.hidden, "fallback playing + hidden")
    check(str(session.nav.current).startswith("4097:"), "fallback ref")
    media.key_cancel()  # EXIT يوقف ويستعيد ويُظهر القائمة، لا يغلق
    check(not media._fallback_playing and not media.hidden and media.closed_count == 0,
          "fallback exit restores list")
    check(str(session.nav.current) == str(session.nav.previous), "previous restored fallback")
    media.key_ok(); fire_timers(); check(media._fallback_playing, "fallback again")
    media.close()  # إغلاق الشاشة أثناء السقوط يوقف الخدمة
    check(str(session.nav.current) == str(session.nav.previous), "close stops fallback")
    portal.key_cancel(); portal.key_cancel()
    check(portal.closed_count == 1, "portal closed once")

def sc_log_limits():
    session = Session()
    media = MediaScreen(session=session, items=[channel()] * 50, executor=SYNC)
    crash_logger.append_log("test", "seed")
    size0 = os.path.getsize(LOG)
    # 1.2.2: ضغطات الاتجاه تُسجَّل تشخيصياً (فهرس قبل/بعد فقط) لحسم
    # عطل up/down من سجل الجهاز؛ سطر قصير لكل ضغطة والسجل محدود
    # الحجم مع تدوير، وبلا fsync كما يتحقق أدناه.
    for _ in range(100):
        media.key_down(); media.key_up()
    grown = os.path.getsize(LOG) - size0
    check(0 < grown < 100 * 2 * 120, "bounded direction log growth: %d" % grown)
    check(open(LOG).read().count("key.direction") == 200, "each direction press logged once")
    calls = []
    real_fsync = os.fsync
    os.fsync = lambda fd: calls.append(fd)
    try:
        crash_logger.append_log("test", "normal")
        check(not calls, "no fsync normal log")
        crash_logger.log_exception("test", RuntimeError("boom"))
        check(len(calls) == 1, "fsync only for errors")
    finally:
        os.fsync = real_fsync
    with open(LOG, "wb") as fh: fh.write(b"x" * (crash_logger.MAX_LOG_BYTES + 10))
    crash_logger.append_log("test", "after rotate")
    check(os.path.exists(LOG + ".1"), "rotated log exists")
    check(os.path.getsize(LOG) < crash_logger.MAX_LOG_BYTES, "log bounded")

def sc_large_list_cache():
    session = Session()
    items = [MediaItem(id=str(i), name="Channel %05d" % i, kind=MediaKind.LIVE,
                       group="G%d" % (i % 20), stream_url="http://h/%d.ts" % i)
             for i in range(20000)]
    media = MediaScreen(session=session, items=items, executor=SYNC)
    check(media.model["count"] == 20000, "large count")
    visible1 = media.visible_items(); rows1 = media.model["items"]
    set_calls = media["list"].set_calls
    for _ in range(50):
        check(media.current_item() is visible1[0], "current from cache")
        media.refresh()
    check(media.visible_items() is visible1, "visible cache identity")
    check(media.model["items"] is rows1, "rows cache identity")
    check(media["list"].set_calls == set_calls, "no re-render same rows")
    media.key_down(); check(media.current_item() is visible1[1], "down in large list")
    media.key_cancel(); check(media.closed_count == 1, "large close")

def sc_close_failure_retry():
    session = Session()
    media = MediaScreen(session=session, items=[channel()], executor=SYNC)
    real_close = Screen.close
    attempts = []
    def flaky(self, *retval):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("close failed once")
        return real_close(self, *retval)
    Screen.close = flaky
    try:
        media.key_cancel()
        check(media.closed_count == 0 and not media.is_closed, "failed close not stuck")
        media.key_cancel()
        check(media.closed_count == 1 and media.is_closed, "retry close succeeds")
        media.key_cancel()
        check(media.closed_count == 1, "no double close after retry")
    finally:
        Screen.close = real_close

def sc_dict_items_regression():
    # انحدار مؤكد من سجل الجهاز: Screen ترث dict وdeleteGUIScreen
    # يستدعي self.items()؛ خاصية items/sources قائمة كانت تُسقط الخروج.
    import threading as _threading
    session = Session(); storage = Storage(DATA)
    screens = [
        PortalScreen(session=session, data_dir=DATA, storage=storage, sources=[]),
        MediaScreen(session=session, items=[channel()], storage=storage, executor=SYNC),
        SubtitlesScreen(session=session),
        AboutScreen(session=session),
    ]
    for scr in screens:
        check(callable(scr.items), "dict.items not shadowed on %s" % type(scr).__name__)
        check(isinstance(scr.sources, dict), "Screen.sources dict intact")
        check(not hasattr(scr, "items") or callable(scr.items), "no items attr")
        scr.key_cancel()  # كان يرمي TypeError في deleteGUIScreen
        check(scr.closed_count == 1, "closed %s" % type(scr).__name__)
        check(len(scr) == 0, "components dict cleared")
        scr.key_cancel()
        check(scr.closed_count == 1, "second cancel safe")

def sc_ui_thread_delivery():
    # callback خلفية لا يُنفَّذ إلا على خيط الواجهة بعد إطلاق المؤقّت،
    # ولا تسليم مباشر من خيط عامل حتى عند فشل ربط المؤقّت كلياً.
    import threading
    import enigma as enigma_mod
    session = Session(); storage = Storage(DATA)
    media = MediaScreen(session=session, items=[channel()], storage=storage)
    main_id = threading.get_ident()
    done = []
    media.run_background(lambda: 42, lambda r, e: done.append((r, threading.get_ident())))
    media.join_background(timeout=5)
    check(done == [], "not delivered from worker thread: %r" % done)
    fire_timers()
    check(done == [(42, main_id)], "delivered on UI thread: %r" % done)
    # مؤقّت مكسور كلياً (لا callback ولا timeout.get/connect):
    class BrokenTimer:
        instances = []
        def __init__(self):
            self.callback = None; self.timeout = _TimeoutNoConnect()
            self.stopped = False; BrokenTimer.instances.append(self)
        def start(self, ms, single=False): pass
        def stop(self): self.stopped = True
    real_timer = enigma_mod.eTimer
    enigma_mod.eTimer = BrokenTimer
    try:
        done2 = []
        media.run_background(lambda: 7, lambda r, e: done2.append((r, threading.get_ident())))
        media.join_background(timeout=5)
        check(done2 == [], "broken timer: still not delivered from worker")
        check(len(media._ui_queue) == 1, "queued for UI thread")
    finally:
        enigma_mod.eTimer = real_timer
    fire_timers()  # مؤقّت polling المنشأ على خيط الواجهة يفرّغ القائمة
    check(done2 == [(7, main_id)], "queue drained on UI thread: %r" % done2)
    media.key_cancel()
    check(media.closed_count == 1, "closed after delivery test")


def _three_channels():
    return [MediaItem(id=str(i), name="Channel %d" % i, kind=MediaKind.LIVE,
                      group="News", stream_url="http://h/%d.ts" % i) for i in (1, 2, 3)]

def sc_player_zap_and_exit_chain():
    session = Session(); storage = Storage(DATA)
    portal = session.open(PortalScreen, data_dir=DATA, storage=storage,
                          sources=[Source(name="M", type=SourceType.M3U, url="http://h/l.m3u", id="m")],
                          executor=SYNC)
    media = session.open(MediaScreen, items=_three_channels(), storage=storage, executor=SYNC)
    check(not portal["actions"].enabled, "portal map disabled under media")
    media["list"].index = 0
    press(media, "ok")
    check(len(MoviePlayer.instances) == 1, "channel player opened")
    player = MoviePlayer.instances[0]
    check(type(player).__name__ == "ChannelPlayerScreen", "custom player %s" % type(player))
    check("mppPlayerActions" in player and player["mppPlayerActions"].prio < 0, "player map priority")
    check(str(session.nav.current).endswith("http%3a//h/1.ts:Channel 1"), "playing ch1 %s" % session.nav.current)
    # up = التالية لا قائمة جهاز؛ CH+ أيضاً؛ التفاف عند الطرف
    press_player(player, "up")
    check(player.playlist_index == 1 and str(session.nav.current).endswith("/2.ts:Channel 2"), "zap up to ch2")
    check(session.service_list_opened == 0, "no device service list on up")
    check(media["list"].index == 1, "list selection synced")
    press_player(player, "channelup")
    check(player.playlist_index == 1, "CH+ opens active list")
    press_player(player, "up")
    check(player.playlist_index == 2, "up to ch3")
    press_player(player, "up")
    check(player.playlist_index == 0, "wrap to ch1")
    press_player(player, "down")
    check(player.playlist_index == 2, "down wraps to ch3")
    press_player(player, "channeldown")
    check(player.playlist_index == 2, "CH- opens recent list")
    check(session.service_list_opened == 0, "no device list during zap")
    # OK/INFO شريط معلومات فقط؛ left/right seek افتراضي
    press_player(player, "ok"); session._dialog_closed(session.dialog_stack[-1]); press_player(player, "info")
    check(player._infobar_shown >= 2 and session.service_list_opened == 0, "ok/info infobar only")
    press_player(player, "left"); press_player(player, "right")
    check(player.playlist_index == 2, "seek keys do not zap")
    # EXIT: مشغّل -> قائمة (مزامنة فهرس) -> بوابات -> خروج نهائي -> إعادة فتح
    press_player(player, "cancel")
    check(player.closed_count == 1, "player closed")
    check(str(session.nav.current) == str(session.nav.previous), "previous restored after player")
    check(media.closed_count == 0 and media["actions"].enabled, "media re-enabled after player")
    check(media["list"].index == 2 and media.current_item().name == "Channel 3", "back at ch3 in list")
    press(media, "cancel")
    check(media.closed_count == 1, "media closed")
    check(portal.closed_count == 0 and portal["actions"].enabled, "portal re-enabled after media")
    press(portal, "cancel")
    check(portal.closed_count == 1, "final exit closes portal")
    check(session.dialog_stack == [], "dialog stack empty after final exit")
    portal2 = session.open(PortalScreen, data_dir=DATA, storage=storage, sources=[], executor=SYNC)
    check(portal2["actions"].enabled, "reopened plugin actions enabled")
    press(portal2, "cancel")
    check(portal2.closed_count == 1 and session.dialog_stack == [], "reopened plugin exits")

def sc_player_zap_slow_and_failure():
    # حلّ بطيء: الأحدث يفوز؛ فشل حلّ لا يعلّق ولا يغيّر القناة
    session = Session(); storage = Storage(DATA); manual = Manual()
    items = _three_channels() + [MediaItem(id="9", name="ZZ Broken", kind=MediaKind.LIVE,
                                           stream_url="file:///etc/passwd")]
    media = session.open(MediaScreen, items=items, storage=storage, executor=SYNC)
    media["list"].index = 0
    press(media, "ok")
    player = MoviePlayer.instances[0]
    media.executor = manual  # حلّ zap يدوي بطيء
    press_player(player, "up")   # هدف 1 معلّق
    press_player(player, "up")   # هدف 2 أحدث
    check(len(manual.jobs) == 2, "two zap jobs queued")
    manual.run_all(); fire_timers()
    check(player.playlist_index == 2, "latest zap wins, index=%d" % player.playlist_index)
    check(str(session.nav.current).endswith("/3.ts:Channel 3"), "playing latest")
    media.executor = SYNC
    press_player(player, "up")   # Broken: مخطط غير صالح
    check(player.playlist_index == 2, "failed zap keeps channel")
    check(player._last_zap_error, "zap error recorded")
    check(str(session.nav.current).endswith("/3.ts:Channel 3"), "still playing ch3")
    press_player(player, "cancel")
    check(player.closed_count == 1, "player exits after failed zap")
    press(media, "cancel"); check(media.closed_count == 1, "media exits")

def sc_deferred_close_and_execbegin():
    # AnimationSetup يؤجل doClose: الشاشة لا تبقى بلا أزرار قبل القبول،
    # وexecBegin يعيد تفعيل الأزرار والمؤقّت بعد رجوع ابن.
    session = Session(); storage = Storage(DATA)
    portal = session.open(PortalScreen, data_dir=DATA, storage=storage, sources=[], executor=SYNC)
    media = session.open(MediaScreen, items=_three_channels(), storage=storage, executor=SYNC)
    check(not portal["actions"].enabled and media["actions"].enabled, "execEnd/Begin map states")
    Screen.defer_close = True
    try:
        press(media, "cancel")
        check(media.closed_count == 0, "doClose deferred")
        check(media["actions"].enabled, "actions stay enabled until close accepted")
        press(media, "cancel")  # لا طلب إغلاق ثانٍ يربك الجلسة
        check(len(session._pending_close) == 1, "single pending close")
        session.process_delay()
    finally:
        Screen.defer_close = False
    check(media.closed_count == 1, "deferred close completed")
    check(portal["actions"].enabled, "portal actions re-enabled on execBegin")
    press(portal, "cancel")
    check(portal.closed_count == 1 and session.dialog_stack == [], "final exit after deferred close")


def sc_device_list_and_player():
    # عطل الجهاز 1.2.0 كاملاً: MenuList لا يتحرك، وopenWithCallback
    # يرفض kwargs، وMoviePlayer القياسي يفتح Movie Selection.
    MenuList.broken = True
    try:
        session = Session(); storage = Storage(DATA)
        portal = session.open(PortalScreen, data_dir=DATA, storage=storage,
                              sources=[Source(name="A", type=SourceType.M3U, url="http://h/a.m3u", id="a"),
                                       Source(name="B", type=SourceType.M3U, url="http://h/b.m3u", id="b")],
                              executor=SYNC)
        press(portal, "down")
        check(portal.selected_index == 1, "portal own index moves")
        check(portal.current_source().name == "B", "portal current is second")
        check(portal["list"].getCurrentIndex() == 0, "broken MenuList still reports 0")
        press(portal, "up")
        check(portal.current_source().name == "A", "portal back to first")

        media = session.open(MediaScreen, items=_three_channels(), storage=storage, executor=SYNC)
        press(media, "down"); press(media, "down")
        check(media.selected_index == 2, "media own index 2")
        check(media.current_item().name == "Channel 3", "current is third not first")
        check(media["list"].index == 2, "visual selection synced to 2")
        check(media["list"].getCurrentIndex() == 0, "broken MenuList reports 0")
        media.refresh(); media.refresh()
        check(media.selected_index == 2 and media.current_item().name == "Channel 3",
              "refresh does not reset cursor")
        press(media, "up")
        check(media.current_item().name == "Channel 2", "up to second")
        press(media, "right")  # التصنيف التالي
        check(media.selected_index == 0, "right cycles category, reset")
        press(media, "left")  # التصنيف السابق (رجوع للكل)
        check(media.selected_index == 0, "left cycles category back")
        press(media, "down")
        # OK يفتح العنصر المحدد فعلياً (الثاني) ومشغّلنا الخاص موضعياً
        press(media, "ok")
        check(len(MoviePlayer.instances) == 1, "player opened despite kwargs rejection")
        player = MoviePlayer.instances[0]
        check(type(player).__name__ == "ChannelPlayerScreen",
              "custom player not standard fallback: %s" % type(player))
        check(str(session.nav.current).endswith("/2.ts:Channel 2"), "playing selected ch2")
        check("ChannelPlayerScreen opened" in open(LOG).read(), "opened player logged")
        press_player(player, "up")
        check(player.playlist_index == 2, "zap up to ch3")
        check(session.movie_selection_opened == 0, "no Movie Selection on zap up")
        check(session.service_list_opened == 0, "no service list on zap up")
        press_player(player, "movie")
        check(session.movie_selection_opened == 0, "movie key shows infobar only")
        press_player(player, "down")
        check(player.playlist_index == 1 and session.movie_selection_opened == 0, "zap down")
        press_player(player, "cancel")
        check(player.closed_count == 1, "player closed")
        check(media.selected_index == 1 and media.current_item().name == "Channel 2",
              "list synced after player return")
        # تغيير التبويب/التصنيف يعيد المؤشر لصفر عمداً فقط
        press(media, "down")
        check(media.selected_index == 2, "down again")
        media.key_green(); fire_timers()  # Movies فارغ
        check(media.selected_index == 0, "tab change resets selection")
        media.key_green(); media.key_green(); fire_timers()  # عودة Live
        press(media, "down")
        media.key_yellow(); fire_timers()  # تصنيف News
        check(media.selected_index == 0, "category change resets selection")
        press(media, "cancel")
        check(media.closed_count == 1, "media closed")
        press(portal, "cancel")
        check(portal.closed_count == 1 and session.dialog_stack == [], "final exit")
    finally:
        MenuList.broken = False



def sc_raw_direction_keys():
    # عطل الجهاز 1.2.1: up/down لا تعمل رغم ActionMap، والنص باهت
    # كأن القائمة غير مركّزة. الاعتراض الخام eActionMap + تفعيل
    # التحديد صراحة، بلا ازدواج وبلا حجب أزرار النظام بعد الخروج.
    KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT = 103, 108, 105, 106
    KEY_CHANNELUP, KEY_CHANNELDOWN = 402, 403
    raw = eActionMap.getInstance()
    session = Session(); storage = Storage(DATA)
    portal = session.open(PortalScreen, data_dir=DATA, storage=storage,
                          sources=[Source(name="M", type=SourceType.M3U, url="http://h/l.m3u", id="m")],
                          executor=SYNC)
    check(len(raw.bindings) == 1, "portal raw bound once: %r" % raw.bindings)
    media = session.open(MediaScreen, items=_three_channels(), storage=storage, executor=SYNC)
    check(len(raw.bindings) == 1, "only foreground screen raw bound (portal execEnd unbound)")
    check(media["list"].selection_enabled is False, "blue selection bar hidden")
    # ضغطة خام تحرك مرة واحدة؛ وصولها عبر ActionMap بعدها ازدواج يُمنع
    check(raw.dispatch(KEY_DOWN, 0) == 1, "raw down handled")
    fire_timers()
    check(media.selected_index == 1, "raw down moved to 1")
    press(media, "down")
    check(media.selected_index == 1, "ActionMap duplicate suppressed, still 1")
    check(raw.dispatch(KEY_DOWN, 1) == 1 and media.selected_index == 1, "break flag no move")
    check(raw.dispatch(KEY_DOWN, 2) == 1, "repeat flag handled")
    fire_timers(); check(media.selected_index == 2, "repeat moved to 2")
    # LEFT/RIGHT في شاشة القنوات = التصنيف السابق/التالي (طلب المستخدم)
    check(raw.dispatch(KEY_RIGHT, 0) == 1, "raw right handled")
    fire_timers(); check(media.selected_index == 0, "right cycles category, selection reset")
    check(raw.dispatch(KEY_LEFT, 0) == 1, "raw left handled")
    fire_timers(); check(media.selected_index == 0, "left cycles category back")
    press(media, "down"); press(media, "down")
    check(media.selected_index == 2, "down twice back to third")
    check(raw.dispatch(999, 0) == 0, "unknown key left to system")
    log_text = open(LOG).read()
    check("key.direction" in log_text and "down index 0->1" in log_text,
          "direction presses logged with before/after index")
    # OK يفتح المحددة (الثالثة)؛ المشغّل يرتبط خاماً والقائمة تفكّ
    press(media, "ok")
    player = MoviePlayer.instances[0]
    check(type(player).__name__ == "ChannelPlayerScreen", "custom player opened")
    check(len(raw.bindings) == 1, "only player raw bound during playback")
    check(raw.dispatch(KEY_UP, 0) == 1, "raw up in player handled")
    fire_timers()
    check(player.playlist_index == 0, "raw up wraps zap to ch1")
    press_player(player, "up")
    check(player.playlist_index == 0, "player ActionMap duplicate suppressed")
    check(raw.dispatch(KEY_CHANNELDOWN, 0) == 1, "raw CH- handled")
    fire_timers(); check(player.playlist_index == 0, "CH- opens recent list")
    check(raw.dispatch(KEY_CHANNELUP, 2) == 1, "raw CH+ repeat handled")
    fire_timers(); check(player.playlist_index == 0, "CH+ opens active list")
    check(raw.dispatch(KEY_LEFT, 0) == 1, "left opens recent list")
    check(raw.dispatch(KEY_RIGHT, 0) == 1, "right opens active list")
    check(session.movie_selection_opened == 0 and session.service_list_opened == 0,
          "no device windows on raw zap")
    check("player.zap" in open(LOG).read(), "zap logged")
    # execEnd لا يفكّ (طبقة الترجمة فوق الفيلم كانت تقتل الزر الأزرق)؛
    # بلا طبقة تمرّ المفاتيح للحوار، وexecBegin يعيد التحكم للمشغّل
    player.execEnd()
    check(len(raw.bindings) == 1, "player execEnd keeps raw for overlay blue")
    check(raw.dispatch(KEY_DOWN, 0) == 0, "dialog above player gets keys")
    player.execBegin()
    check(len(raw.bindings) == 1, "player execBegin raw still bound once")
    press_player(player, "cancel")
    check(player.closed_count == 1, "player closed")
    check(len(raw.bindings) == 1, "media raw rebound on return")
    check(media.selected_index == 0 and media.current_item().name == "Channel 1",
          "list synced to last watched")
    press(media, "cancel")
    check(media.closed_count == 1 and len(raw.bindings) == 1, "portal raw rebound")
    press(portal, "cancel")
    check(portal.closed_count == 1 and session.dialog_stack == [], "final exit")
    check(len(raw.bindings) == 0, "no raw binding leaks after final exit")
    check(raw.dispatch(KEY_DOWN, 0) == 0, "system keys free after exit")

SCENARIOS = {
    "screens_all_buttons": sc_screens_all_buttons,
    "m3u_movieplayer": sc_m3u_movieplayer,
    "exit_during_load": sc_exit_during_load,
    "series_tabs_categories": sc_series_tabs_categories,
    "provider_error_and_no_nav": sc_provider_error_and_no_nav,
    "fallback_no_movieplayer": sc_fallback_no_movieplayer,
    "log_limits": sc_log_limits,
    "large_list_cache": sc_large_list_cache,
    "close_failure_retry": sc_close_failure_retry,
    "dict_items_regression": sc_dict_items_regression,
    "ui_thread_delivery": sc_ui_thread_delivery,
    "player_zap_and_exit_chain": sc_player_zap_and_exit_chain,
    "player_zap_slow_and_failure": sc_player_zap_slow_and_failure,
    "deferred_close_and_execbegin": sc_deferred_close_and_execbegin,
    "device_list_and_player": sc_device_list_and_player,
    "raw_direction_keys": sc_raw_direction_keys,
}
SCENARIOS[scenario]()
print("SIMULATION_OK", scenario)
'''


class TestEnigma2Simulation(unittest.TestCase):
    def run_scenario(self, name):
        proc = subprocess.run(
            [sys.executable, "-c", SCRIPT, name, PROJECT_ROOT],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(
            proc.returncode, 0,
            "scenario %s failed\nstdout:\n%s\nstderr:\n%s"
            % (name, proc.stdout, proc.stderr))
        self.assertIn("SIMULATION_OK %s" % name, proc.stdout)

    def test_screens_all_buttons_open_close(self):
        self.run_scenario("screens_all_buttons")

    def test_m3u_channel_opens_movieplayer_and_restores(self):
        self.run_scenario("m3u_movieplayer")

    def test_player_zap_and_exit_chain(self):
        self.run_scenario("player_zap_and_exit_chain")

    def test_player_zap_slow_and_failure(self):
        self.run_scenario("player_zap_slow_and_failure")

    def test_deferred_close_and_execbegin(self):
        self.run_scenario("deferred_close_and_execbegin")

    def test_exit_during_load_callback_after_close(self):
        self.run_scenario("exit_during_load")

    def test_series_tabs_categories_episodes(self):
        self.run_scenario("series_tabs_categories")

    def test_provider_error_redacted_and_no_nav(self):
        self.run_scenario("provider_error_and_no_nav")

    def test_fallback_without_movieplayer(self):
        self.run_scenario("fallback_no_movieplayer")

    def test_log_limits_no_fsync_per_press(self):
        self.run_scenario("log_limits")

    def test_large_list_cache(self):
        self.run_scenario("large_list_cache")

    def test_close_failure_retry(self):
        self.run_scenario("close_failure_retry")

    def test_dict_items_not_shadowed_close_regression(self):
        self.run_scenario("dict_items_regression")

    def test_background_callback_only_on_ui_thread(self):
        self.run_scenario("ui_thread_delivery")

    def test_device_broken_list_and_movie_selection(self):
        self.run_scenario("device_list_and_player")

    def test_raw_direction_keys_and_focus(self):
        self.run_scenario("raw_direction_keys")

    def test_skin_list_colors_explicit(self):
        # نص القائمة الباهت على الجهاز: ألوان صريحة متباينة في كل سكين
        import xml.etree.ElementTree as ET
        for name in ("media_fhd.xml", "portal_fhd.xml", "subtitles_fhd.xml"):
            path = os.path.join(PROJECT_ROOT, "skin_fhd", name)
            root = ET.parse(path).getroot()
            lists = [w for w in root.iter("widget") if w.get("name") == "list"]
            self.assertEqual(len(lists), 1, name)
            widget = lists[0]
            for attr in ("foregroundColor", "backgroundColor",
                         "selectionForegroundColor", "selectionBackgroundColor"):
                self.assertTrue(widget.get(attr), "%s missing %s" % (name, attr))
            self.assertNotEqual(widget.get("foregroundColor"),
                                widget.get("backgroundColor"), name)
            self.assertNotEqual(widget.get("selectionForegroundColor"),
                                widget.get("selectionBackgroundColor"), name)


if __name__ == "__main__":
    unittest.main()
