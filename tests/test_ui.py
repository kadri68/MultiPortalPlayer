# -*- coding: utf-8 -*-
"""اختبارات واجهات FHD (بدون enigma)."""
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
# عزل مجلد البيانات الافتراضي عن جهاز التطوير (YELLOW يكتب قالباً عند الحاجة)
os.environ.setdefault("MULTIPORTALPLAYER_DATA_DIR",
                      tempfile.mkdtemp(prefix="mpp-test-ui-"))

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.storage import Storage  # noqa: E402
from MultiPortalPlayer.player.resume import ResumeManager, key_for_media_item  # noqa: E402
from MultiPortalPlayer.player.subtitles import SubtitleSettings, SubtitleTrack  # noqa: E402
from MultiPortalPlayer.providers.media import MediaItem, MediaKind  # noqa: E402
from MultiPortalPlayer.ui.base_screen import SafeScreen, ENIGMA2_AVAILABLE  # noqa: E402
from MultiPortalPlayer.ui.portals_screen import PortalScreen  # noqa: E402
from MultiPortalPlayer.ui.media_screen import MediaScreen  # noqa: E402
from MultiPortalPlayer.ui.subtitles_screen import SubtitlesScreen  # noqa: E402
from MultiPortalPlayer.ui.skin_fhd import load_skin_xml, list_skins, FHD_WIDTH, FHD_HEIGHT  # noqa: E402

SKIN_DIR = os.path.join(PROJECT_ROOT, "skin_fhd")


def _items():
    return [
        MediaItem(id="1", name="World News", kind=MediaKind.LIVE, source_id="s", stream_url="http://x/1", group="News", number=1),
        MediaItem(id="2", name="Drama Film", kind=MediaKind.MOVIE, source_id="s", stream_url="http://x/2", year="2020", rating=8.0, stream_id="2"),
        MediaItem(id="3", name="The Show", kind=MediaKind.SERIES, source_id="s", stream_id="3", year="2021"),
    ]


class TestSkin(unittest.TestCase):
    def test_fhd_resolution(self):
        self.assertEqual((FHD_WIDTH, FHD_HEIGHT), (1920, 1080))

    def test_xml_files_exist_and_parse(self):
        names = list_skins()
        self.assertIn("portal_fhd.xml", names)
        self.assertIn("media_fhd.xml", names)
        self.assertIn("subtitles_fhd.xml", names)
        for name in ("portal_fhd.xml", "media_fhd.xml", "subtitles_fhd.xml", "skin.xml"):
            path = os.path.join(SKIN_DIR, name)
            self.assertTrue(os.path.exists(path), name)
            ET.parse(path)  # صالح XML

    def test_screen_size_fhd(self):
        for name in ("portal_fhd.xml", "media_fhd.xml", "subtitles_fhd.xml"):
            root = ET.parse(os.path.join(SKIN_DIR, name)).getroot()
            self.assertEqual(root.get("size"), "1920,1080", name)

    def test_load_skin_xml(self):
        xml = load_skin_xml("media_fhd.xml")
        self.assertIn("MediaScreen", xml)


class TestPortalScreen(unittest.TestCase):
    def test_construct_without_enigma(self):
        self.assertFalse(ENIGMA2_AVAILABLE)  # في الاختبار لا enigma
        srcs = [Source(name="P", type=SourceType.STALKER, url="http://x", mac="00:1A:79:AA:BB:CC", id="s1"),
                Source(name="M", type=SourceType.M3U, url="http://x.m3u", id="s2")]
        scr = PortalScreen(session=None, sources=srcs)
        self.assertEqual(scr.title_text, "MultiPortalKadripro")
        model = scr.model
        self.assertEqual(model["source_count"], 2)
        self.assertEqual(len(model["sources"]), 2)
        self.assertIn("search", model["actions"])
        self.assertEqual(scr.skin_name, "portal_fhd.xml")

    def test_is_safe_screen(self):
        self.assertIsInstance(PortalScreen(session=None), SafeScreen)


class TestMediaScreen(unittest.TestCase):
    def test_tabs_filter_sort(self):
        scr = MediaScreen(session=None, items=_items())
        # التبويب الافتراضي live
        self.assertEqual(scr.active_tab, "live")
        self.assertEqual(scr.model["count"], 1)
        scr.set_tab("movies"); self.assertEqual(scr.model["count"], 1)
        scr.set_tab("series"); self.assertEqual(scr.model["count"], 1)
        scr.set_tab("live")
        scr.set_filter("nope"); self.assertEqual(scr.model["count"], 0)
        scr.set_filter(""); scr.set_sort("name")

    def test_resume_options_and_playback(self):
        with tempfile.TemporaryDirectory() as d:
            rm = ResumeManager(Storage(d))
            items = _items()
            key = key_for_media_item(items[1])
            rm.save(key, 100.0, duration_seconds=3600.0, name="Drama Film", kind="movie", force=True)
            scr = MediaScreen(session=None, items=items, resume_manager=rm, player_mode="exteplayer3")
            opts = scr.resume_options(items[1])
            self.assertTrue(opts["has_resume"]); self.assertEqual(opts["mode"], "resume")
            # resume
            pb_resume = scr.playback_for(items[1], restart=False)
            self.assertEqual(pb_resume.extra["start_position_seconds"], 100.0)
            self.assertEqual(pb_resume.extra["resume_mode"], "resume")
            self.assertTrue(pb_resume.service_reference.startswith("5002:"))  # exteplayer3
            # restart من البداية
            pb_restart = scr.playback_for(items[1], restart=True)
            self.assertEqual(pb_restart.extra["start_position_seconds"], 0.0)
            self.assertEqual(pb_restart.extra["resume_mode"], "restart")

    def test_skin_name(self):
        self.assertEqual(MediaScreen(session=None, items=[]).skin_name, "media_fhd.xml")

    def test_color_buttons_real_actions(self):
        # GREEN يدور التبويب، YELLOW يدور التصنيف، RED مفضلة، INFO تفاصيل
        with tempfile.TemporaryDirectory() as d:
            scr = MediaScreen(session=None, items=_items(), storage=Storage(d))
            self.assertEqual(scr.active_tab, "live")
            scr.key_green()
            self.assertEqual(scr.active_tab, "movies")
            scr.key_green(); scr.key_green()
            self.assertEqual(scr.active_tab, "live")
            scr.key_yellow()  # مجموعة News محلياً
            self.assertEqual(scr.model["category"]["name"], "News")
            self.assertTrue(scr.toggle_item_favorite(scr.current_item()))
            self.assertIn("أُضيفت إلى المفضلة", scr.last_message)
            self.assertIn("World News", scr.key_info())
            self.assertFalse(scr.model["loading"])
            self.assertIsNone(scr.model["error"])


class TestSubtitlesScreen(unittest.TestCase):
    def test_controls(self):
        scr = SubtitlesScreen(session=None, settings=SubtitleSettings(), tracks=[SubtitleTrack(id="t1", name="Eng", path="/x.srt")])
        self.assertTrue(scr.settings.enabled)
        self.assertFalse(scr.toggle())  # تعطيل
        scr.set_language("ar"); self.assertEqual(scr.settings.language, "ar")
        scr.set_delay_ms(200); self.assertEqual(scr.settings.delay_ms, 200)
        self.assertEqual(scr.adjust_delay_ms(50), 250)
        self.assertEqual(scr.adjust_font_size(5), scr.settings.font_size)
        scr.set_color("yellow"); scr.set_position("top")
        scr.select_track("t1"); self.assertEqual(scr.settings.subtitle_path, "/x.srt")
        m = scr.model
        self.assertEqual(m["track_count"], 1)
        self.assertIn("subdl_search", m["actions"])
        self.assertIn("embedded", m["actions"])
        self.assertIn("external", m["actions"])

    def test_subdl_absent_safe(self):
        with tempfile.TemporaryDirectory() as d:
            scr = SubtitlesScreen(session=None, subdl=None, data_dir=d,
                                  key_loader=lambda path=None: "")
            self.assertEqual(scr.search_subdl("x"), [])
            # حالة المفتاح ظاهرة مع إرشاد الملف، وGREEN يعيد القراءة
            self.assertFalse(scr.model["subdl_key_present"])
            self.assertIn("subdl_key.txt", scr.model["subdl_key_status"])
            status = scr.key_green()
            self.assertFalse(status["present"])

    def test_skin_name(self):
        self.assertEqual(SubtitlesScreen(session=None).skin_name, "subtitles_fhd.xml")


if __name__ == "__main__":
    unittest.main()


class TestMenuListWithoutInvalidate(unittest.TestCase):
    def test_set_items_menu_list_without_invalidate(self):
        """OpenATV MenuList has setList but no invalidate; never evaluate lst.invalidate."""
        try:
            from MultiPortalPlayer.ui import base_screen
            from MultiPortalPlayer.ui.base_screen import SafeScreen
        except ImportError:  # pragma: no cover
            from ui import base_screen  # type: ignore
            from ui.base_screen import SafeScreen  # type: ignore

        class MenuListNoInvalidate:
            def __init__(self):
                self.list = []
                self.received = None

            def setList(self, items):
                self.received = list(items)
                self.list = list(items)

        class FakeScreen(dict):
            pass

        menu_list = MenuListNoInvalidate()
        screen = FakeScreen(list=menu_list)
        screen._list_rows = []  # type: ignore[attr-defined]

        old = base_screen.ENIGMA2_AVAILABLE
        base_screen.ENIGMA2_AVAILABLE = True
        try:
            SafeScreen.set_items(screen, [{"name": "قناة", "type": "Live", "url": "http://x"}, "plain"])
        finally:
            base_screen.ENIGMA2_AVAILABLE = old

        self.assertIsNotNone(menu_list.received)
        self.assertEqual(len(menu_list.received), 2)
        # MenuList يتوقع tuples لا strings خام (حماية طبقة C++)
        self.assertIsInstance(menu_list.received[0], tuple)
        self.assertIn("channel", menu_list.received[0][0])
        self.assertEqual(menu_list.received[1], ("   plain",))
        self.assertFalse(hasattr(menu_list, "invalidate"))


class TestPortalActionMapAndReliability(unittest.TestCase):
    def test_portal_screen_source_rows_are_populated_and_builtin_merged(self):
        scr = PortalScreen(session=None)
        self.assertGreaterEqual(scr.model["source_count"], 1)
        self.assertGreaterEqual(len(scr._list_rows), 1)
        names = [str(row) for row in scr._list_rows]
        self.assertTrue(any("M3U" in row or "MultiPortalPlayer" in row or "قنوات" in row for row in names))
        self.assertTrue(any(getattr(s, "id", "") == "builtin-arabic-m3u" for s in scr.source_list))

    def test_all_required_key_handlers_exist_and_are_callable(self):
        scr = PortalScreen(session=None)
        for key in ("ok", "cancel", "red", "green", "yellow", "blue", "menu", "info", "up", "down", "left", "right"):
            with self.subTest(key=key):
                handler = getattr(scr, "key_" + key, None)
                self.assertTrue(callable(handler), "key_%s handler=none" % key)
                handler()   # no AttributeError / silent crash

    def test_key_cancel_calls_self_close(self):
        scr = PortalScreen(session=None)
        called = []
        scr.close = lambda *args, **kwargs: called.append(True)  # type: ignore[method-assign]
        result = scr.key_cancel()
        self.assertIsNone(result)
        self.assertEqual(called, [True])

    def test_key_cancel_logs_exception_instead_of_restart_or_raise(self):
        scr = PortalScreen(session=None)
        def boom(*args, **kwargs):
            raise RuntimeError("close failed")
        scr.close = boom  # type: ignore[method-assign]
        try:
            scr.key_cancel()
        except Exception as exc:  # noqa: BLE001
            self.fail("key_cancel must not raise: %s" % exc)

    def test_refresh_and_set_items_are_crash_guarded(self):
        scr = PortalScreen(session=None)
        original_set_items = scr.set_items
        def bad_set_items(items):
            raise RuntimeError("list failed")
        scr.set_items = bad_set_items  # type: ignore[method-assign]
        try:
            scr.refresh()   # internally fallback also calls safe `set_items`; never raises
        except Exception as exc:  # noqa: BLE001
            self.fail("refresh must not raise: %s" % exc)
        scr.set_items = original_set_items  # type: ignore[method-assign]
        scr._list_rows = []
        try:
            original_set_items([{"name": "X", "type": "M3U"}])
        except Exception as exc:  # noqa: BLE001
            self.fail("set_items must not raise: %s" % exc)


class TestCancelSessionFallback(unittest.TestCase):
    def test_key_cancel_logs_error_without_session_double_close(self):
        scr = PortalScreen(session=None)
        def bad_close(*args, **kwargs):
            raise RuntimeError("self.close failed")
        scr.close = bad_close  # type: ignore[method-assign]
        session_calls = []
        class FakeSession:
            def close(self, screen=None):
                session_calls.append(screen)
        scr.session = FakeSession()
        scr.key_cancel()   # no raise + no `session.close` retry; no double close
        self.assertEqual(session_calls, [])


class TestRealSessionNavigation(unittest.TestCase):
    def test_key_ok_opens_media_screen_in_enigma2(self):
        class FakeSession:
            def __init__(self):
                self.opened = []
            def open(self, screen_cls, *args, **kwargs):
                self.opened.append((screen_cls, args, kwargs))
                return "opened"
            def close(self, *args, **kwargs):
                pass

        scr = PortalScreen(session=None, sources=[
            Source(name="M3U", type=SourceType.M3U, url="http://x.m3u", id="m3u1"),
        ])
        session = FakeSession()
        scr.session = session
        scr.key_ok()
        self.assertTrue(session.opened)
        opened_cls, args, kwargs = session.opened[0]
        self.assertEqual(opened_cls.__name__, "MediaScreen")
        self.assertIn("items", kwargs)
        self.assertEqual(kwargs.get("title"), "M3U")
        self.assertIn("player_mode", kwargs)
        # توصيل كامل: مصدر + تخزين + مدير استئناف يمرَّر لشاشة الوسائط
        self.assertEqual(kwargs["source"].id, "m3u1")
        self.assertIsNotNone(kwargs["storage"])
        self.assertIsNotNone(kwargs["resume_manager"])
        self.assertIn("provider", kwargs)
        self.assertIn("provider_factory", kwargs)

    def test_color_and_menu_open_real_screens_or_dialogs_in_enigma2(self):
        class FakeSession:
            def __init__(self):
                self.opened = []
            def open(self, screen_cls, *args, **kwargs):
                self.opened.append((getattr(screen_cls, "__name__", str(screen_cls)), args, kwargs))
                return "opened"
            def close(self, *args, **kwargs):
                pass

        scr = PortalScreen(session=None, sources=[Source(name="M", type=SourceType.M3U, url="http://x", id="m")])
        session = FakeSession(); scr.session = session
        scr.key_menu()
        self.assertIn("SettingsScreen", [x[0] for x in session.opened])

    def test_key_cancel_does_not_double_close(self):
        scr = PortalScreen(session=None, sources=[])
        calls = []
        scr.close = lambda *args, **kwargs: calls.append(1)  # type: ignore[method-assign]
        scr.key_cancel()
        self.assertEqual(calls, [1])


class TestEnigma2ActionCoverage(unittest.TestCase):
    def test_all_required_buttons_work_with_enigma2_available_and_session(self):
        import MultiPortalPlayer.ui.base_screen as base_screen

        class FakeSession:
            def __init__(self):
                self.opened = []
                self.closed = 0
            def open(self, screen_cls, *args, **kwargs):
                self.opened.append((getattr(screen_cls, "__name__", str(screen_cls)), kwargs))
                return "ok"
            def close(self, *args, **kwargs):
                self.closed += 1

        scr = PortalScreen(session=None, sources=[Source(name="S", type=SourceType.M3U, url="http://x", id="s")])
        session = FakeSession(); scr.session = session
        old_enigma = base_screen.ENIGMA2_AVAILABLE
        base_screen.ENIGMA2_AVAILABLE = True
        try:
            # cancel أخيراً: بعد الإغلاق لا تُنفَّذ بقية الأزرار
            for key in ("ok", "red", "green", "yellow", "blue", "menu", "info", "up", "down", "left", "right", "cancel"):
                handler = getattr(scr, "key_" + key)
                handler()
        finally:
            base_screen.ENIGMA2_AVAILABLE = old_enigma
        opened_names = [name for name, kwargs in session.opened]
        self.assertIn("MediaScreen", opened_names)
        self.assertIn("SettingsScreen", opened_names)
        # MessageBox dialogs are verified separately with `Screens.MessageBox` stubs; no fake requirement here.


class TestMediaCancelOnce(unittest.TestCase):
    def test_media_screen_key_cancel_calls_close_once(self):
        scr = MediaScreen(session=None, items=_items())
        calls = []
        scr.close = lambda *args, **kwargs: calls.append(1)  # type: ignore[method-assign]
        scr.key_cancel()
        scr.key_cancel()   # `_closing` guard prevents duplicate close
        self.assertEqual(calls, [1])


class TestSelectionMarker(unittest.TestCase):
    """علامة >> تتحرك مع الفهرس (شريط MenuList لا يتحرك على الجهاز)."""

    def test_marker_moves_with_down_key(self):
        scr = MediaScreen(session=None, items=_items())
        scr.set_items(_items())
        self.assertTrue(scr._last_rendered[0][0].startswith(">> "))
        scr.key_down()
        self.assertEqual(scr.selected_index, 1)
        self.assertTrue(scr._last_rendered[1][0].startswith(">> "))
        self.assertFalse(scr._last_rendered[0][0].startswith(">> "))
        scr.key_down()
        self.assertTrue(scr._last_rendered[2][0].startswith(">> "))



class TestWindowedListAndCategories(unittest.TestCase):
    def test_window_follows_selection_below_fold(self):
        items = [MediaItem(id=str(i), name="ch%d" % i, kind=MediaKind.LIVE,
                           source_id="s", stream_url="http://x/%d" % i)
                 for i in range(30)]
        scr = MediaScreen(session=None, items=items)
        scr.refresh()
        self.assertEqual(len(scr._last_rendered), 8)  # صفوف القنوات افتراضياً
        for _ in range(14):  # ضغطتان لعبور صف الاختصارات والصف الملون
            scr.key_down()
        self.assertEqual(scr.selected_index, 12)
        self.assertEqual(scr._window_start, 8)
        marked = [r[0] for r in scr._last_rendered if r[0].startswith(">> ")]
        self.assertEqual(len(marked), 1)
        self.assertIn("ch2", marked[0])  # فرز بالاسم

    def test_left_right_cycle_categories(self):
        items = [
            MediaItem(id="1", name="a", kind=MediaKind.LIVE, source_id="s",
                      stream_url="http://x/a", group="News"),
            MediaItem(id="2", name="b", kind=MediaKind.LIVE, source_id="s",
                      stream_url="http://x/b", group="Docs"),
        ]
        scr = MediaScreen(session=None, items=items)
        scr.refresh()
        self.assertIn("الكل", scr._category_line())
        scr.key_right()
        self.assertNotIn("الكل", scr._category_line())
        scr.key_left()
        self.assertIn("الكل", scr._category_line())
