# -*- coding: utf-8 -*-
"""اختبارات توصيل الواجهة بالمزوّدين (مزوّد وهمي، بلا enigma/شبكة).

تغطي: فتح Xtream/Stalker وعرض العناصر بعد التحميل، تبديل التبويب،
حلقات المسلسل وCancel، خطأ منقّح بلا كلمة مرور، استيراد TXT بـ YELLOW
من مجلد بيانات مؤقت، قالب المثال، حالة مفتاح SubDL، تنقيح السجل.
"""
import os
import sys
import tempfile
import threading
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.storage import Storage  # noqa: E402
from MultiPortalPlayer.player.resume import ResumeManager, key_for_media_item  # noqa: E402
from MultiPortalPlayer.providers.media import (  # noqa: E402
    Category, Episode, MediaItem, MediaKind, Season, Series)
from MultiPortalPlayer.ui import crash_logger  # noqa: E402
from MultiPortalPlayer.ui.portals_screen import PortalScreen  # noqa: E402
from MultiPortalPlayer.ui.media_screen import MediaScreen  # noqa: E402
from MultiPortalPlayer.ui.subtitles_screen import SubtitlesScreen  # noqa: E402
import MultiPortalPlayer.plugin as plugin  # noqa: E402

SYNC = lambda fn: fn()  # noqa: E731 - executor متزامن للاختبارات
SECRET = "s3cr3t-pass"


class FakeProvider:
    """مزوّد وهمي بواجهة Xtream/Stalker الموحّدة."""

    provider_type = "xtream"

    def __init__(self, source=None, *, fail=False):
        self.source = source
        self.fail = fail
        self.calls = []

    def authenticate(self):
        self.calls.append("authenticate")
        if self.fail:
            raise RuntimeError(
                "auth failed http://host.example/player_api.php"
                "?username=user1&password=%s" % SECRET)
        return True

    def live_categories(self):
        self.calls.append("live_categories")
        return [Category(id="10", name="News", kind=MediaKind.LIVE),
                Category(id="11", name="Sport", kind=MediaKind.LIVE)]

    def vod_categories(self):
        self.calls.append("vod_categories")
        return [Category(id="20", name="Drama", kind=MediaKind.MOVIE)]

    def series_categories(self):
        self.calls.append("series_categories")
        return [Category(id="30", name="Shows", kind=MediaKind.SERIES)]

    def live_streams(self, category_id=None):
        self.calls.append(("live_streams", category_id))
        items = [
            MediaItem(id="1", name="News One", kind=MediaKind.LIVE, category_id="10",
                      stream_url="http://host.example/live/user1/%s/1.ts" % SECRET),
            MediaItem(id="2", name="Sport One", kind=MediaKind.LIVE, category_id="11",
                      stream_url="http://host.example/live/user1/%s/2.ts" % SECRET),
        ]
        return [i for i in items if category_id is None or i.category_id == str(category_id)]

    def vod_streams(self, category_id=None):
        self.calls.append(("vod_streams", category_id))
        return [MediaItem(id="5", name="Drama Film", kind=MediaKind.MOVIE, category_id="20",
                          stream_url="http://host.example/movie/user1/%s/5.mp4" % SECRET,
                          year="2020", rating=8.0)]

    def series(self, category_id=None):
        self.calls.append(("series", category_id))
        return [MediaItem(id="7", name="The Show", kind=MediaKind.SERIES, stream_id="7",
                          category_id="30", year="2021")]

    def series_info(self, series_id):
        self.calls.append(("series_info", series_id))
        return Series(id=str(series_id), name="The Show", seasons=[
            Season(number=1, episodes=[
                Episode(id="71", title="Pilot", season=1, episode=1, stream_id="71",
                        stream_url="http://host.example/series/user1/%s/71.mp4" % SECRET),
                Episode(id="72", title="Second", season=1, episode=2, stream_id="72",
                        stream_url="http://host.example/series/user1/%s/72.mp4" % SECRET),
            ]),
        ])


class FakeStalkerProvider(FakeProvider):
    provider_type = "stalker"

    def live_streams(self, category_id=None):
        self.calls.append(("live_streams", category_id))
        return [MediaItem(id="9", name="Portal Channel", kind=MediaKind.LIVE,
                          cmd="ffmpeg http://portal.example/ch9")]

    def create_link(self, cmd):
        self.calls.append(("create_link", cmd))
        return "ffmpeg http://portal.example/resolved/ch9.ts"

    def resolve_stream_url(self, item):
        self.calls.append(("resolve_stream_url", getattr(item, "id", item)))
        return self.create_link(item.cmd)


def _xtream_source():
    return Source(name="My Xtream", type=SourceType.XTREAM,
                  url="http://host.example:8080", username="user1",
                  password=SECRET, id="xt1")


def _stalker_source():
    return Source(name="My Portal", type=SourceType.STALKER,
                  url="http://portal.example/c", mac="00:1A:79:AA:BB:CC", id="st1")


class TestOpenProviderSources(unittest.TestCase):
    def test_open_xtream_shows_items_after_load(self):
        with tempfile.TemporaryDirectory() as d:
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  sources=[_xtream_source()],
                                  provider_factory=lambda src: FakeProvider(src),
                                  executor=SYNC)
            media = portal.key_ok()
            self.assertIsInstance(media, MediaScreen)
            self.assertFalse(media.model["loading"])
            self.assertIsNone(media.model["error"])
            names = [row["name"] for row in media.model["items"]]
            self.assertEqual(names, ["News One", "Sport One"])
            self.assertIn("authenticate", media.provider.calls)
            # لا كلمة مرور في النموذج المعروض
            self.assertNotIn(SECRET, str(media.model))

    def test_open_stalker_and_play_resolves_via_create_link(self):
        with tempfile.TemporaryDirectory() as d:
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  sources=[_stalker_source()],
                                  provider_factory=lambda src: FakeStalkerProvider(src),
                                  executor=SYNC)
            media = portal.key_ok()
            self.assertEqual([r["name"] for r in media.model["items"]], ["Portal Channel"])
            playback = media.key_ok()
            self.assertIsNotNone(playback)
            self.assertIn("resolved/ch9.ts", playback.url)
            self.assertTrue(any(c[0] == "create_link" for c in media.provider.calls
                                if isinstance(c, tuple)))

    def test_loading_state_then_items_with_real_thread(self):
        gate = threading.Event()

        class SlowProvider(FakeProvider):
            def authenticate(self):
                gate.wait(5)
                return True

        media = MediaScreen(session=None, source=_xtream_source(),
                            provider_factory=lambda src: SlowProvider(src))
        self.assertTrue(media.model["loading"])
        gate.set()
        media.join_background(timeout=5)
        self.assertFalse(media.model["loading"])
        self.assertEqual(media.model["count"], 2)

    def test_provider_error_shown_redacted_without_password(self):
        media = MediaScreen(session=None, source=_xtream_source(),
                            provider_factory=lambda src: FakeProvider(src, fail=True),
                            executor=SYNC)
        self.assertFalse(media.model["loading"])
        self.assertIsNotNone(media.model["error"])
        self.assertNotIn(SECRET, media.model["error"])
        self.assertNotIn(SECRET, str(media._list_rows))
        self.assertTrue(any("خطأ" in str(row) for row in media._list_rows))


class TestTabsCategoriesEpisodes(unittest.TestCase):
    def _media(self, d):
        return MediaScreen(session=None, source=_xtream_source(),
                           provider=FakeProvider(), storage=Storage(d), executor=SYNC)

    def test_green_cycles_tab_and_lazy_loads_movies(self):
        with tempfile.TemporaryDirectory() as d:
            media = self._media(d)
            self.assertEqual(media.active_tab, "live")
            self.assertNotIn("vod_streams", [c[0] for c in media.provider.calls
                                             if isinstance(c, tuple)])
            media.key_green()
            self.assertEqual(media.active_tab, "movies")
            self.assertEqual([r["name"] for r in media.model["items"]], ["Drama Film"])
            media.key_green()
            self.assertEqual(media.active_tab, "series")
            media.key_green()
            self.assertEqual(media.active_tab, "live")  # دورة كاملة، من الذاكرة

    def test_yellow_cycles_category_and_reloads_filtered(self):
        with tempfile.TemporaryDirectory() as d:
            media = self._media(d)
            media.key_yellow()  # News
            self.assertEqual(media.model["category"]["name"], "News")
            self.assertEqual([r["name"] for r in media.model["items"]], ["News One"])
            self.assertIn(("live_streams", "10"), media.provider.calls)
            media.key_yellow()  # Sport
            self.assertEqual([r["name"] for r in media.model["items"]], ["Sport One"])
            media.key_yellow()  # الكل
            self.assertIsNone(media.model["category"])
            self.assertEqual(media.model["count"], 2)

    def test_ok_series_shows_episodes_and_cancel_returns(self):
        with tempfile.TemporaryDirectory() as d:
            media = self._media(d)
            media.set_tab("series")
            media.key_ok()
            self.assertEqual(media.model["mode"], "episodes")
            self.assertEqual([r["name"] for r in media.model["items"]],
                             ["Pilot", "Second"])
            closed = []
            media.close = lambda *a, **k: closed.append(True)
            media.key_cancel()  # يرجع لقائمة المسلسلات، لا إغلاق
            self.assertEqual(closed, [])
            self.assertEqual(media.model["mode"], "list")
            self.assertEqual([r["name"] for r in media.model["items"]], ["The Show"])
            media.key_cancel()  # الآن يغلق
            self.assertEqual(closed, [True])

    def test_episode_play_and_resume_position_stored(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            media = MediaScreen(session=None, source=_xtream_source(),
                                provider=FakeProvider(), storage=storage, executor=SYNC)
            media.set_tab("movies")
            movie = media.current_item()
            rm = ResumeManager(storage)
            rm.save(key_for_media_item(movie), 120.0, duration_seconds=3600.0,
                    name=movie.name, kind="movie", force=True)
            playback = media.key_ok()
            self.assertEqual(playback.extra["start_position_seconds"], 120.0)
            self.assertEqual(playback.extra["pending_seek_seconds"], 120.0)

    def test_red_toggles_item_favorite_with_message(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            media = MediaScreen(session=None, source=_xtream_source(),
                                provider=FakeProvider(), storage=storage, executor=SYNC)
            self.assertTrue(media.toggle_item_favorite(media.current_item()))
            self.assertIn("أُضيفت إلى المفضلة", media.last_message)
            self.assertEqual(len(storage.list_favorites()), 1)
            self.assertNotIn(SECRET, str(storage.list_favorites()[0].to_dict()))
            self.assertFalse(media.toggle_item_favorite(media.current_item()))
            self.assertIn("أُزيلت من المفضلة", media.last_message)
            self.assertEqual(len(storage.list_favorites()), 0)

    def test_info_and_blue_pass_current_title(self):
        with tempfile.TemporaryDirectory() as d:
            media = self._media(d)
            info = media.key_info()
            self.assertIn("News One", info)
            self.assertIn("http://host.example", info)  # رابط القناة بطلب المستخدم
            subs = media.key_blue()
            self.assertIsInstance(subs, SubtitlesScreen)
            self.assertEqual(subs.media_title, "News One")


class TestM3ULocalFiltering(unittest.TestCase):
    def test_m3u_tabs_and_group_category_local(self):
        items = [
            MediaItem(id="a", name="Chan A", kind=MediaKind.LIVE, group="News",
                      stream_url="http://x.example/a.m3u8"),
            MediaItem(id="b", name="Chan B", kind=MediaKind.LIVE, group="Sport",
                      stream_url="http://x.example/b.m3u8"),
            MediaItem(id="c", name="Film C", kind=MediaKind.MOVIE, group="Movies",
                      stream_url="http://x.example/c.mp4"),
        ]
        source = Source(name="List", type=SourceType.M3U,
                        url="http://x.example/list.m3u8", id="m1")
        media = MediaScreen(session=None, source=source,
                            m3u_loader=lambda src: list(items), executor=SYNC)
        self.assertEqual(media.model["count"], 2)  # live فقط
        media.key_yellow()  # أول مجموعة أبجدياً: News
        self.assertEqual([r["name"] for r in media.model["items"]], ["Chan A"])
        media.key_green()  # movies محلياً
        self.assertEqual([r["name"] for r in media.model["items"]], ["Film C"])
        playback = media.key_ok()
        self.assertIn("c.mp4", playback.url)


class TestPortalImportAndDisplay(unittest.TestCase):
    def test_yellow_imports_txt_from_data_dir_and_sources_dir(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "accounts.txt"), "w", encoding="utf-8") as fh:
                fh.write("name=Imported Xtream, type=xtream, "
                         "server=http://host.example:8080, username=user1, "
                         "password=%s\n" % SECRET)
            os.makedirs(os.path.join(d, "sources"))
            with open(os.path.join(d, "sources", "portals.txt"), "w", encoding="utf-8") as fh:
                fh.write("name=Imported Portal, type=stalker, "
                         "portal=http://portal.example/c, mac=00:1A:79:AA:BB:CC\n")
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d))
            names = [s.name for s in portal.source_list]
            self.assertIn("Imported Xtream", names)
            self.assertIn("Imported Portal", names)
            # ملف جديد ثم YELLOW يعيد الاستيراد ويعرض العدد
            with open(os.path.join(d, "xtream.txt"), "w", encoding="utf-8") as fh:
                fh.write("name=Second Xtream, type=xtream, "
                         "server=http://other.example, username=u2, password=p2\n")
            result = portal.key_yellow()
            self.assertEqual(result["imported"], 3)
            self.assertIn("3", portal.last_message)
            self.assertIn("Second Xtream", [s.name for s in portal.source_list])
            self.assertNotIn(SECRET, str(portal.model))

    def test_yellow_creates_example_template_never_imported(self):
        with tempfile.TemporaryDirectory() as d:
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d))
            result = portal.key_yellow()
            template = os.path.join(d, "accounts.example.txt")
            self.assertTrue(os.path.isfile(template))
            self.assertEqual(result["template"], template)
            self.assertEqual(result["imported"], 0)
            # إعادة الاستيراد لا تلتقط القالب أبداً
            result2 = portal.key_yellow()
            self.assertEqual(result2["imported"], 0)
            self.assertEqual(result2["files"], 0)

    def test_list_and_info_show_safe_label_only(self):
        with tempfile.TemporaryDirectory() as d:
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  sources=[_xtream_source()])
            row = portal.model["sources"][0]
            self.assertEqual(row["url"], "http://host.example:8080")
            self.assertNotIn(SECRET, str(portal.model))
            info = portal.key_info()
            self.assertIn("http://host.example:8080", info)
            self.assertIn("user1", info)  # INFO بطلب المستخدم على شاشته

    def test_green_search_by_name_and_red_favorite_messages(self):
        with tempfile.TemporaryDirectory() as d:
            storage = Storage(d)
            portal = PortalScreen(session=None, data_dir=d, storage=storage,
                                  sources=[_xtream_source(), _stalker_source()])
            portal.key_green("portal")
            self.assertEqual([s.name for s in portal.visible_sources()], ["My Portal"])
            portal.key_green("")
            self.assertEqual(len(portal.visible_sources()), 2)
            self.assertTrue(portal.toggle_portal_favorite(portal.current_source()))
            self.assertFalse(portal.toggle_portal_favorite(portal.current_source()))


class TestImportAndDeleteInvalid(unittest.TestCase):
    def test_legacy_imported_source_is_collected(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "imported.m3u"), "w",
                      encoding="utf-8") as fh:
                fh.write("#EXTM3U\n#EXTINF:-1,Chan\nhttp://x.example/a.m3u8\n")
            with open(os.path.join(d, "imported_source.txt"), "w",
                      encoding="utf-8") as fh:
                fh.write("name=Legacy List.m3u8, type=m3u, url=file://%s\n"
                         % os.path.join(d, "imported.m3u"))
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d))
            self.assertIn("Legacy List.m3u8",
                          [s.name for s in portal.visible_sources()])

    def test_import_m3u_from_playlist_shows_and_selects_it(self):
        with tempfile.TemporaryDirectory() as d:
            playlist_dir = os.path.join(d, "hdd", "playlist")
            os.makedirs(playlist_dir)
            path = os.path.join(playlist_dir, "My List.m3u8")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n"
                         "#EXTINF:-1 group-title=\"News\",Chan A\n"
                         "http://x.example/a.m3u8\n"
                         "#EXTINF:-1 group-title=\"Sport\",Chan B\n"
                         "http://x.example/b.m3u8\n")
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  executor=SYNC)
            checks = []
            portal.check_accounts = lambda targets=None: checks.append(targets)
            portal._import_file(path, "m3u")
            visible = portal.visible_sources()
            self.assertIn("My List", [s.name for s in visible])
            self.assertEqual(portal.current_source().name, "My List")
            self.assertIn("2 قناة", portal.last_message)
            self.assertEqual(checks, [])  # لا فحص حسابات عند استيراد M3U
            self.assertTrue(os.path.isfile(
                os.path.join(d, "sources", "My List.m3u8")))

    def test_import_accounts_unhides_and_invalid_file_keeps_old(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, "accounts.txt")
            with open(old, "w", encoding="utf-8") as fh:
                fh.write("name=Old, type=xtream, server=http://old.example, "
                         "username=u, password=p\n")
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  executor=SYNC)
            portal._context_action(portal.current_source(), "delete_all")
            self.assertNotIn("Old",
                             [s.name for s in portal.visible_sources()])
            checks = []
            portal.check_accounts = lambda targets=None: checks.append(
                [s.name for s in targets or []])
            # ملف بلا حسابات لا يمسح accounts.txt الحالي
            bad = os.path.join(d, "bad.txt")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("hello\n")
            portal._import_file(bad, "accounts")
            with open(old, encoding="utf-8") as fh:
                self.assertIn("Old", fh.read())
            # إعادة استيراد نفس الحساب صراحة تُظهره من جديد
            chosen = os.path.join(d, "chosen.txt")
            with open(chosen, "w", encoding="utf-8") as fh:
                fh.write("name=Old, type=xtream, server=http://old.example, "
                         "username=u, password=p\n")
            portal._import_file(chosen, "accounts")
            self.assertIn("Old", [s.name for s in portal.visible_sources()])
            self.assertEqual(checks, [["Old"]])

    def test_import_accounts_adds_and_never_deletes_previous(self):
        with tempfile.TemporaryDirectory() as d:
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  executor=SYNC)
            portal.check_accounts = lambda targets=None: None
            first = os.path.join(d, "first.txt")
            with open(first, "w", encoding="utf-8") as fh:
                fh.write("name=First, type=xtream, server=http://a.example, "
                         "username=u, password=<redacted>\n")
            portal._import_file(first, "accounts")
            self.assertIn("First", [s.name for s in portal.visible_sources()])
            second = os.path.join(d, "second.txt")
            with open(second, "w", encoding="utf-8") as fh:
                fh.write("http://b.example/c/\n"
                         "00:1A:79:00:00:01  March 23, 2027\n")
            portal._import_file(second, "accounts")
            names = [s.name for s in portal.visible_sources()]
            self.assertIn("First", names)  # السابق لا يُمسح
            stats = portal.source_stats()
            self.assertEqual(stats["xtream"], 1)
            self.assertEqual(stats["stalker"], 1)
            self.assertGreaterEqual(stats["total"], 2)
            self.assertIn("أُضيف 1", portal.last_message)
            # إعادة استيراد الملف نفسه لا تضاعف الحسابات.
            portal._import_file(second, "accounts")
            self.assertEqual(portal.source_stats()["stalker"], 1)
            self.assertIn("كان موجوداً", portal.last_message)

    def test_delete_invalid_uses_real_status_shape(self):
        with tempfile.TemporaryDirectory() as d:
            sources = [
                Source(name="Failed", type=SourceType.XTREAM,
                       url="http://a.example", username="u", password="p",
                       id="failed"),
                Source(name="NoExpiry", type=SourceType.STALKER,
                       url="http://b.example/c", mac="00:1A:79:AA:BB:CC",
                       id="noexpiry"),
                Source(name="Expired", type=SourceType.XTREAM,
                       url="http://c.example", username="u", password="p",
                       id="expired"),
                Source(name="Valid", type=SourceType.XTREAM,
                       url="http://d.example", username="u", password="p",
                       id="valid"),
                Source(name="List", type=SourceType.M3U,
                       url="http://e.example/list.m3u8", id="list"),
            ]
            portal = PortalScreen(session=None, data_dir=d, storage=Storage(d),
                                  sources=sources, executor=SYNC)
            count = portal._apply_delete_invalid({
                "failed": {"ok": False, "expires_at": None, "error": "X"},
                "noexpiry": {"ok": True, "expires_at": None, "error": None},
                "expired": {"ok": True, "expires_at": 1000000000,
                            "error": None},
                "valid": {"ok": True, "expires_at": 4102444800,
                          "error": None},
            })
            self.assertEqual(count, 3)
            self.assertEqual([s.name for s in portal.visible_sources()],
                             ["Valid", "List"])
            # حذف الكل يحذف الحسابات فقط ويبقي M3U
            portal._context_action(portal.current_source(), "delete_all")
            self.assertEqual([s.name for s in portal.visible_sources()],
                             ["List"])


class TestLocalM3UOpening(unittest.TestCase):
    def test_imported_local_m3u_opens_with_channels_groups_logo(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "list.m3u8")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n"
                         "#EXTINF:-1 group-title=\"News\" "
                         "tvg-logo=\"http://img.example/a.png\",Chan A\n"
                         "http://x.example/a.m3u8\n"
                         "#EXTINF:-1 group-title=\"Sport\",Chan B\n"
                         "http://x.example/b.m3u8\n")
            with open(os.path.join(d, "app_settings.json"), "w",
                      encoding="utf-8") as fh:
                fh.write('{"preview": false}')
            source = Source(name="list", type=SourceType.M3U,
                            url="file://" + path, id="local-list")
            media = MediaScreen(session=None, source=source, data_dir=d,
                                storage=Storage(d), executor=SYNC)
            self.assertEqual([i.name for i in media.all_items],
                             ["Chan A", "Chan B"])
            self.assertEqual(media.all_items[0].group, "News")
            self.assertEqual(media.all_items[0].logo,
                             "http://img.example/a.png")
            self.assertIsNone(media.error)
            media.join_background(timeout=5)
            media.close()

    def test_media_screen_has_no_broken_enigma2_import(self):
        # الخطأ على الجهاز كان No module named 'm3u_parser' بسبب استيراد
        # MediaItem من models ثم السقوط لاستيراد أعلى لا يعمل على Enigma2.
        with open(os.path.join(PROJECT_ROOT, "ui", "media_screen.py"),
                  encoding="utf-8") as fh:
            code = fh.read()
        self.assertNotIn("from ..models import MediaItem", code)
        self.assertNotIn("logo_url=", code)


class TestSubtitlesKeyStatus(unittest.TestCase):
    def test_key_status_masked_and_green_reloads(self):
        state = {"key": ""}
        with tempfile.TemporaryDirectory() as d:
            subs = SubtitlesScreen(session=None, data_dir=d,
                                   key_loader=lambda path=None: state["key"],
                                   media_title="Drama Film")
            self.assertFalse(subs.model["subdl_key_present"])
            self.assertIn("subdl_key.txt", subs.model["subdl_key_status"])
            state["key"] = "TESTKEY123456"
            status = subs.key_green()
            self.assertTrue(status["present"])
            self.assertEqual(status["masked"], "***")
            self.assertTrue(subs.model["subdl_key_present"])
            self.assertNotIn("TESTKEY123456", str(subs.model))
            self.assertNotIn("TESTKEY123456", subs.last_message)


class TestRedactedLogging(unittest.TestCase):
    def test_crash_logger_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            log_path = os.path.join(d, "error.log")
            old = crash_logger.ERROR_LOG_PATH
            crash_logger.ERROR_LOG_PATH = log_path
            try:
                try:
                    raise RuntimeError(
                        "failed http://host.example/live/user1/%s/1.ts "
                        "password=%s" % (SECRET, SECRET))
                except RuntimeError as exc:
                    returned = crash_logger.log_exception("unit", exc)
                with open(log_path, encoding="utf-8") as fh:
                    saved = fh.read()
            finally:
                crash_logger.ERROR_LOG_PATH = old
            self.assertNotIn(SECRET, saved)
            self.assertNotIn(SECRET, returned)
            self.assertIn("RuntimeError", saved)

    def test_plugin_main_does_not_log_raw_kwargs(self):
        with tempfile.TemporaryDirectory() as d:
            log_path = os.path.join(d, "error.log")
            old = crash_logger.ERROR_LOG_PATH
            crash_logger.ERROR_LOG_PATH = log_path

            class FailingSession:
                def open(self, screen, *args, **kwargs):
                    raise ValueError("cannot render")

            try:
                plugin.main(FailingSession(), password=SECRET, token=SECRET)
                with open(log_path, encoding="utf-8") as fh:
                    saved = fh.read()
            finally:
                crash_logger.ERROR_LOG_PATH = old
            self.assertIn("main called", saved)
            self.assertNotIn(SECRET, saved)


if __name__ == "__main__":
    unittest.main()
