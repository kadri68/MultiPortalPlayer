# -*- coding: utf-8 -*-
"""اختبارات التحسينات: بيانات المطور + SubDL key + M3U عربي مدمج + تحديث تلقائي + cache + GitHub."""
import os
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.developer import (  # noqa: E402
    DEVELOPER_EMAIL, DEVELOPER_NAME, DEVELOPER_PHONE, DEVELOPER_PHONE_LTR,
    DEVELOPER_REGION, DEVELOPER_SCHOOL, LTR_ISOLATE, POP_DIRECTIONAL_ISOLATE,
    developer_info, phone_ltr, phone_plain, phone_tel_uri,
)
from MultiPortalPlayer.models import SourceType  # noqa: E402
from MultiPortalPlayer.m3u_auto import (  # noqa: E402
    ARABIC_M3U_SOURCE_NAME, ARABIC_M3U_URL, BUILTIN_ARABIC_M3U, M3UAutoUpdater,
    arabic_m3u_source,
)
from MultiPortalPlayer.player.subtitles import (  # noqa: E402
    SUBDL_DEFAULT_API_KEY, SubDLClient, SubtitleSettings, SubtitleSettingsStore,
)
from MultiPortalPlayer.ui.about_screen import AboutScreen  # noqa: E402
from mock_server import MockHTTPServer  # noqa: E402

AR_M3U = "#EXTM3U\n#EXTINF:-1 tvg-id=\"x\" group-title=\"News\",قناة\nhttp://x/1\n#EXTINF:-1 group-title=\"Documentary\",وثائقي\nhttp://x/2\n"


class TestDeveloperInfo(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(DEVELOPER_NAME, "الأستاذ محمد قادري")
        self.assertEqual(DEVELOPER_EMAIL, "kadri68@gmail.com")
        self.assertEqual(DEVELOPER_PHONE, "0662692987")
        self.assertIn("محمد الأخضر فيلالي", DEVELOPER_SCHOOL)
        self.assertIn("غرداية", DEVELOPER_REGION)
        self.assertIn("أستاذ مادة الفيزياء", developer_info()["title"])
        self.assertIn("الجزائر", developer_info()["region"])

    def test_phone_ltr_isolation(self):
        # رقم LTR معزول: LRI + number + PDI، وليس معكوساً
        self.assertEqual(phone_plain(), "0662692987")
        out = phone_ltr()
        self.assertEqual(out, LTR_ISOLATE + "0662692987" + POP_DIRECTIONAL_ISOLATE)
        self.assertTrue(out.startswith(LTR_ISOLATE)); self.assertTrue(out.endswith(POP_DIRECTIONAL_ISOLATE))
        self.assertIn("0662692987", out)
        self.assertEqual(DEVELOPER_PHONE_LTR, phone_ltr())
        self.assertEqual(phone_tel_uri(), "tel:0662692987")
        # ليس الرقم معكوساً
        self.assertNotIn("78 92396 260", out)

    def test_about_screen(self):
        scr = AboutScreen(session=None)
        m = scr.model
        self.assertEqual(m["name"], "الأستاذ محمد قادري")
        self.assertEqual(m["email"], "kadri68@gmail.com")
        self.assertEqual(m["phone"], "0662692987")
        self.assertEqual(m["phone_ltr"], phone_ltr())
        self.assertTrue(m["phone_display"].startswith(LTR_ISOLATE))
        self.assertEqual(m["phone_tel"], "tel:0662692987")
        self.assertIn("محمد الأخضر فيلالي", m["school"])
        txt = scr.as_text()
        self.assertIn("0662692987", txt)
        self.assertTrue(scr.skin_name == "about_fhd.xml")

    def test_about_skin_exists(self):
        self.assertTrue(os.path.exists(os.path.join(PROJECT_ROOT, "skin_fhd", "about_fhd.xml")))

    def test_plugin_exposes_developer(self):
        import MultiPortalPlayer.plugin as plugin
        self.assertEqual(plugin.DEVELOPER_NAME, "الأستاذ محمد قادري")
        self.assertEqual(plugin.DEVELOPER_PHONE, "0662692987")
        self.assertTrue(hasattr(plugin, "open_about"))


class TestSubDLKey(unittest.TestCase):
    def test_no_default_key(self):
        self.assertEqual(SUBDL_DEFAULT_API_KEY, "")
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"MULTIPORTALPLAYER_DATA_DIR": d}, clear=False):
            os.environ.pop("SUBDL_API_KEY", None)
            os.environ.pop("SUBDL_API_KEY_FILE", None)
            c = SubDLClient(api_key=None, base_url="http://x")
            self.assertEqual(c.api_key, "")
            c2 = SubDLClient(api_key="", base_url="http://x")
            self.assertEqual(c2.api_key, "")
            with self.assertRaises(Exception) as ctx:
                c.search_subtitles(title="Film")
            self.assertIn("subdl_key.txt", str(ctx.exception))

    def test_override_key(self):
        c = SubDLClient(api_key="MY_KEY", base_url="http://x")
        self.assertEqual(c.api_key, "MY_KEY")

    def test_env_override(self):
        old = os.environ.get("SUBDL_API_KEY")
        os.environ["SUBDL_API_KEY"] = "ENV_KEY"
        try:
            c = SubDLClient(api_key=None, base_url="http://x")
            self.assertEqual(c.api_key, "ENV_KEY")
            # api_key صريح يتغلّب على env
            self.assertEqual(SubDLClient(api_key="X", base_url="http://x").api_key, "X")
        finally:
            if old is None:
                os.environ.pop("SUBDL_API_KEY", None)
            else:
                os.environ["SUBDL_API_KEY"] = old

    def test_from_settings(self):
        s = SubtitleSettings(language="ar", subdl_api_key="CUSTOM", subdl_base_url="http://subdl", subdl_language="en")
        c = SubDLClient.from_settings(s)
        self.assertEqual(c.api_key, "CUSTOM")
        self.assertEqual(c.base_url, "http://subdl")
        self.assertEqual(c.language, "en")
        # فارغ وبلا env/ملف → لا مفتاح (لا يوجد مفتاح افتراضي مدمج)
        s2 = SubtitleSettings(subdl_api_key=None)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"MULTIPORTALPLAYER_DATA_DIR": d}, clear=False):
            os.environ.pop("SUBDL_API_KEY", None)
            os.environ.pop("SUBDL_API_KEY_FILE", None)
            self.assertEqual(SubDLClient.from_settings(s2).api_key, "")

    def test_subtitle_settings_store_external_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "subtitles.json")
            store = SubtitleSettingsStore(path)
            store.update(language="ar", subdl_api_key="K", font_size=40)
            store.set_subdl_api_key("K2")
            # إعادة تحميل من الملف الخارجي
            store2 = SubtitleSettingsStore(path).load()
            self.assertEqual(store2.subdl_api_key, "K2")
            self.assertEqual(store2.language, "ar")
            self.assertEqual(store2.font_size, 40)
            self.assertEqual(store2.subdl_base_url, "https://api.subdl.com/api/v1")
            self.assertTrue(os.path.exists(path))
            # effective key
            self.assertEqual(SubtitleSettingsStore(path).load().subdl_api_key, "K2")
            st = SubtitleSettingsStore(path); st.load(); self.assertEqual(st.effective_subdl_api_key(), "K2")

    def test_subtitles_screen_make_subdl(self):
        from MultiPortalPlayer.ui.subtitles_screen import SubtitlesScreen
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"MULTIPORTALPLAYER_DATA_DIR": d}, clear=False):
            os.environ.pop("SUBDL_API_KEY", None)
            os.environ.pop("SUBDL_API_KEY_FILE", None)
            scr = SubtitlesScreen(session=None, settings=SubtitleSettings(subdl_api_key=None))
            client = scr.make_subdl()
            self.assertEqual(client.api_key, "")
            scr.set_subdl_api_key("Z")
            self.assertEqual(scr.make_subdl().api_key, "Z")


class TestArabicM3UAutoUpdate(unittest.TestCase):
    def test_builtin_arabic_source(self):
        self.assertEqual(ARABIC_M3U_URL, "https://iptv-org.github.io/iptv/languages/ara.m3u")
        src = arabic_m3u_source()
        self.assertEqual(src.type, SourceType.M3U)
        self.assertEqual(src.url, ARABIC_M3U_URL)
        self.assertEqual(src.name, ARABIC_M3U_SOURCE_NAME)
        self.assertEqual(src.extra.get("language"), "ar")
        self.assertTrue(src.extra.get("auto_update"))
        self.assertTrue(src.extra.get("builtin"))
        self.assertEqual(BUILTIN_ARABIC_M3U.type, SourceType.M3U)
        # قابل للتغيير/التجاوز
        custom = arabic_m3u_source(url="http://x/list.m3u", name="X")
        self.assertEqual(custom.url, "http://x/list.m3u")

    def _server(self, body=AR_M3U, status=200):
        return MockHTTPServer(lambda req, raw: (status, body.encode(), {"Content-Type": "audio/x-mpegurl"}))

    def test_refresh_and_cache(self):
        with tempfile.TemporaryDirectory() as d, self._server() as srv:
            cache = os.path.join(d, "ara.m3u")
            up = M3UAutoUpdater(srv.base_url + "/ara.m3u", cache, ttl_seconds=3600, timeout=5, retries=0)
            self.assertTrue(up.is_stale())  # لا cache
            res = up.refresh()
            self.assertTrue(res.updated); self.assertFalse(res.from_cache); self.assertIsNone(res.error)
            self.assertEqual(res.playlist.count, 2)
            self.assertTrue(os.path.exists(cache))
            self.assertIn("News", res.playlist.groups)
            # cache طازج
            self.assertFalse(up.is_stale())
            cached = up.read_cached_playlist()
            self.assertEqual(cached.count, 2)
            # load بدون شبكة → cache
            self.assertEqual(up.load(allow_network=False).count, 2)
            self.assertEqual(up.load(force_refresh=False).count, 2)

    def test_filter_group(self):
        with tempfile.TemporaryDirectory() as d, self._server() as srv:
            up = M3UAutoUpdater(srv.base_url + "/a.m3u", os.path.join(d, "c.m3u"), timeout=5, retries=0)
            news = up.filter_group("News")
            self.assertEqual(len(news), 1); self.assertEqual(news[0].name, "قناة")

    def test_items(self):
        with tempfile.TemporaryDirectory() as d, self._server() as srv:
            up = M3UAutoUpdater(srv.base_url + "/a.m3u", os.path.join(d, "c.m3u"), timeout=5, retries=0)
            items = up.items()
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0].source_name, ARABIC_M3U_SOURCE_NAME)

    def test_safe_fallback_on_network_failure_with_cache(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "cached.m3u")
            with open(cache, "w", encoding="utf-8") as fh:
                fh.write(AR_M3U)
            # رابط فاشل + cache موجود → سقوط آمن
            up = M3UAutoUpdater("http://127.0.0.1:1/dead.m3u", cache, timeout=1, retries=0)
            res = up.refresh()
            self.assertTrue(res.from_cache); self.assertIsNotNone(res.error); self.assertEqual(res.playlist.count, 2)
            self.assertEqual(up.load(force_refresh=True).count, 2)

    def test_safe_fallback_no_cache_empty(self):
        up = M3UAutoUpdater("http://127.0.0.1:1/dead.m3u", None, timeout=1, retries=0)
        res = up.refresh()
        self.assertEqual(res.playlist.count, 0)   # لا انهيار
        self.assertIsNotNone(res.error)
        self.assertEqual(up.load(force_refresh=True).count, 0)

    def test_async_refresh(self):
        with tempfile.TemporaryDirectory() as d, self._server() as srv:
            up = M3UAutoUpdater(srv.base_url + "/a.m3u", os.path.join(d, "c.m3u"), timeout=5, retries=0)
            fut = up.refresh_async()
            res = fut.result(timeout=5)
            self.assertTrue(res.updated)
            self.assertEqual(res.playlist.count, 2)

    def test_ttl_stale(self):
        with tempfile.TemporaryDirectory() as d, self._server() as srv:
            up = M3UAutoUpdater(srv.base_url + "/a.m3u", os.path.join(d, "c.m3u"), ttl_seconds=0.0, timeout=5, retries=0)
            up.refresh()
            self.assertTrue(up.is_stale())  # ttl=0 → دائماً قديم


    def test_html_response_does_not_replace_valid_cache(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "cached.m3u")
            with open(cache, "w", encoding="utf-8") as fh:
                fh.write(AR_M3U)
            with self._server(body="<html><body>error</body></html>") as srv:
                up = M3UAutoUpdater(srv.base_url + "/ara.m3u", cache, timeout=5, retries=0)
                res = up.refresh()
            self.assertTrue(res.from_cache)
            self.assertEqual(res.playlist.count, 2)
            with open(cache, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), AR_M3U)

    def test_empty_response_does_not_replace_valid_cache(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "cached.m3u")
            with open(cache, "w", encoding="utf-8") as fh:
                fh.write(AR_M3U)
            with self._server(body="") as srv:
                up = M3UAutoUpdater(srv.base_url + "/ara.m3u", cache, timeout=5, retries=0)
                res = up.refresh()
            self.assertTrue(res.from_cache)
            self.assertEqual(res.playlist.count, 2)

    def test_fetch_rejects_non_http_scheme(self):
        up = M3UAutoUpdater("ftp://x.example/list.m3u", None, timeout=1, retries=0)
        with self.assertRaises(ValueError):
            up.fetch_text()
        res = up.refresh()
        self.assertEqual(res.playlist.count, 0)
        self.assertIsNotNone(res.error)


class TestGitHubActions(unittest.TestCase):
    def test_workflow_exists(self):
        p = os.path.join(PROJECT_ROOT, ".github", "workflows", "build-ipk.yml")
        self.assertTrue(os.path.exists(p))
        with open(p, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("unittest discover -s tests", content)
        self.assertIn("build_ipk.sh", content)
        self.assertIn(".ipk", content)
        self.assertIn("release", content.lower())


class TestDefaultsAndPlayers(unittest.TestCase):
    def test_new_defaults_font40_no_preview_adult_hidden(self):
        from MultiPortalPlayer.app_settings import DEFAULTS, load_settings
        self.assertEqual(DEFAULTS["font_size"], 40)
        self.assertFalse(DEFAULTS["preview"])
        self.assertFalse(DEFAULTS["adult"])
        with tempfile.TemporaryDirectory() as d:
            settings = load_settings(d)
            self.assertEqual(settings["font_size"], 40)
            self.assertFalse(settings["preview"])
            self.assertFalse(settings["adult"])

    def test_settings_player_names_and_restore_defaults(self):
        from MultiPortalPlayer.app_settings import save_settings
        from MultiPortalPlayer.ui.settings_screen import SettingsScreen
        with tempfile.TemporaryDirectory() as d:
            save_settings(d, {"font_size": 30, "preview": True,
                              "adult": True, "player": "system"})
            screen = SettingsScreen(session=None, data_dir=d)
            names = [row["name"] for row in screen._rows()]
            self.assertTrue(any("ServiceMP3 (4097)" in n for n in names))
            keys = [row["key"] for row in screen._rows()]
            screen._selected_index = keys.index("defaults")
            screen._change(1)
            self.assertEqual(screen.settings["font_size"], 40)
            self.assertFalse(screen.settings["preview"])
            self.assertFalse(screen.settings["adult"])


class TestPerPageRows(unittest.TestCase):
    def test_row_defaults_per_page(self):
        from MultiPortalPlayer.app_settings import DEFAULTS, load_settings
        self.assertEqual(DEFAULTS["rows_accounts"], 8)
        self.assertEqual(DEFAULTS["rows_channels"], 8)
        self.assertEqual(DEFAULTS["rows_groups"], 8)
        self.assertEqual(DEFAULTS["rows_settings"], 12)
        with tempfile.TemporaryDirectory() as d:
            settings = load_settings(d)
            self.assertEqual(settings["rows_settings"], 12)

    def test_settings_rows_adjustable_and_shortcut_row_in_skins(self):
        from MultiPortalPlayer.ui.settings_screen import SettingsScreen
        with tempfile.TemporaryDirectory() as d:
            screen = SettingsScreen(session=None, data_dir=d)
            keys = [row["key"] for row in screen._rows()]
            for key in ("rows_accounts", "rows_channels", "rows_groups",
                        "rows_settings"):
                self.assertIn(key, keys)
            screen._selected_index = keys.index("rows_accounts")
            screen._change(1)
            self.assertEqual(screen.settings["rows_accounts"], 9)
        for skin in ("portal_fhd.xml", "media_fhd.xml"):
            with open(os.path.join(PROJECT_ROOT, "skin_fhd", skin),
                      encoding="utf-8") as fh:
                xml = fh.read()
            for label in ("تفضيل", "المفضلة", "السجل", "مسح", "بحث", "معلومات", "مساعدة", "تحديث"):
                self.assertIn(label, xml, skin)


class TestShortcutFocusAndLabels(unittest.TestCase):
    def test_down_past_last_row_focuses_shortcuts(self):
        from MultiPortalPlayer.providers.media import MediaItem, MediaKind
        from MultiPortalPlayer.ui.media_screen import MediaScreen
        items = [MediaItem(id=str(i), name="ch%d" % i, kind=MediaKind.LIVE,
                           source_id="s", stream_url="http://x/%d" % i)
                 for i in range(3)]
        scr = MediaScreen(session=None, items=items)
        scr.refresh()
        scr.select_index(2)
        scr.key_down()
        self.assertEqual(scr._shortcut_focus, 0)
        scr.key_right()
        self.assertEqual(scr._shortcut_focus, 1)
        scr.key_up()
        self.assertIsNone(scr._shortcut_focus)

    def test_new_button_labels(self):
        for skin in ("portal_fhd.xml", "media_fhd.xml"):
            with open(os.path.join(PROJECT_ROOT, "skin_fhd", skin),
                      encoding="utf-8") as fh:
                xml = fh.read()
            self.assertIn('text="السجل"', xml, skin)
            self.assertIn('text="تعديل"', xml, skin)
            self.assertIn("shortcut_focus", xml, skin)
        with open(os.path.join(PROJECT_ROOT, "skin_fhd", "portal_fhd.xml"),
                  encoding="utf-8") as fh:
            self.assertIn('text="فحص"', fh.read())


if __name__ == "__main__":
    unittest.main()


class TestSubtitleControls(unittest.TestCase):
    def test_settings_cycle_and_persist(self):
        import tempfile, app_settings
        with tempfile.TemporaryDirectory() as d:
            app_settings._cache.clear()
            self.assertEqual(app_settings.load_settings(d)["sub_lang"], "ar")
            self.assertEqual(app_settings.cycle_sub_setting(d, "sub_size"), "large")
            self.assertEqual(app_settings.cycle_sub_setting(d, "sub_color"), "yellow")
            self.assertEqual(app_settings.cycle_sub_setting(d, "sub_bg"), "none")
            self.assertEqual(app_settings.cycle_sub_setting(d, "sub_pos"), 1)
            self.assertEqual(app_settings.cycle_sub_setting(d, "sub_lang"), "en")
            app_settings._cache.clear()
            st = app_settings.load_settings(d)
            self.assertEqual((st["sub_size"], st["sub_color"], st["sub_bg"], st["sub_pos"], st["sub_lang"]),
                             ("large", "yellow", "none", 1, "en"))

    def test_huge_sizes_and_choice_memory(self):
        import os, tempfile, app_settings
        with tempfile.TemporaryDirectory() as d:
            app_settings._cache.clear()
            for expected in ("large", "xlarge", "huge", "xhuge", "small"):
                self.assertEqual(
                    app_settings.cycle_sub_setting(d, "sub_size"), expected)
            app_settings._cache.clear()
            self.assertEqual(app_settings.load_settings(d)["sub_size"], "small")
            from MultiPortalPlayer.player.subtitles import (
                save_subtitle_choice, load_subtitle_choice)
            sub_dir = os.path.join(d, "subtitles"); os.makedirs(sub_dir)
            srt = os.path.join(sub_dir, "film_ar.srt")
            with open(srt, "w", encoding="utf-8") as fh:
                fh.write("1\n00:00:01,000 --> 00:00:02,000\nمرحبا\n")
            self.assertTrue(save_subtitle_choice(d, "Some Film", 2024, "ar", srt))
            self.assertEqual(load_subtitle_choice(d, "Some Film", 2024), srt)
            self.assertEqual(load_subtitle_choice(d, "some film", None), srt)
            self.assertIsNone(load_subtitle_choice(d, "Other Film", 2024))
            os.remove(srt)
            self.assertIsNone(load_subtitle_choice(d, "Some Film", 2024))

    def test_wrap_huge_subtitle(self):
        from MultiPortalPlayer.ui.player_screen import SeekbarOverlayScreen
        long_line = " ".join(["كلمة"] * 40)
        wrapped = SeekbarOverlayScreen._wrap(long_line, 104)
        self.assertGreaterEqual(wrapped.count("\n"), 1)
        self.assertLessEqual(len(wrapped.split("\n")), 3)

    def test_srt_cues_and_delay(self):
        from MultiPortalPlayer.player.subtitles import parse_srt_cues, cue_at
        cues = parse_srt_cues("1\n00:00:01,000 --> 00:00:03,000\nمرحبا\n\n2\n00:00:04,000 --> 00:00:05,500\n<b>أهلا</b>\n")
        self.assertEqual(len(cues), 2)
        self.assertEqual(cue_at(cues, 2000), "مرحبا")
        self.assertEqual(cue_at(cues, 2000, 1500), "")
        self.assertEqual(cue_at(cues, 4500), "أهلا")
        from MultiPortalPlayer.player.subtitles import clean_film_title
        self.assertEqual(clean_film_title("EN ▎ G20")[0], "G20")


class TestListCacheV2(unittest.TestCase):
    def test_roundtrip_and_legacy_read(self):
        import json, os, tempfile, list_cache
        from MultiPortalPlayer.providers.media import MediaItem, MediaKind

        class Cat:
            id = "7"; name = "أفلام"
        items = [MediaItem(id="1", name="Film", kind=MediaKind.MOVIE,
                           stream_id="9", category_id="7"),
                 MediaItem(id="2", name="Chan", kind=MediaKind.LIVE)]
        with tempfile.TemporaryDirectory() as d:
            size = list_cache.save_list(d, "k|u", "movies", items, [Cat()])
            self.assertGreater(size, 0)
            self.assertTrue(list_cache.cache_exists(d, "k|u", "movies"))
            self.assertTrue(list_cache.cache_is_current(d, "k|u", "movies"))
            got, cats, saved = list_cache.load_list(d, "k|u", "movies")
            self.assertEqual([g["name"] for g in got], ["Film", "Chan"])
            self.assertEqual(got[0]["kind"], "movie")
            self.assertEqual(cats[0]["name"], "أفلام")
            # صيغة قديمة (قاموس لكل عنصر) ما تزال تُقرأ
            path = list_cache._cache_file(d, "old", "live")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"saved_at": 5, "items": [{"name": "X", "kind": "live"}],
                           "categories": [{"id": 1, "name": "G"}]}, fh)
            got, cats, saved = list_cache.load_list(d, "old", "live")
            self.assertEqual(got[0]["name"], "X")
            self.assertFalse(list_cache.cache_is_current(d, "old", "live"))

    def test_seekbar_does_not_clear_subtitle_cues(self):
        import pathlib
        src = pathlib.Path("ui/player_screen.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("self._sub_cues = []"), 2)  # التهيئة + إلغاء الترجمة فقط


class TestSubtitleEncoding(unittest.TestCase):
    def test_cp1256_arabic_srt_decodes(self):
        from MultiPortalPlayer.player.subtitles import (
            decode_subtitle_bytes, parse_srt_cues)
        raw = "1\n00:00:01,000 --> 00:00:03,000\nمرحبا بالعالم\n".encode("cp1256")
        cues = parse_srt_cues(decode_subtitle_bytes(raw))
        self.assertEqual(cues[0][2], "مرحبا بالعالم")
        raw8 = "مرحبا".encode("utf-8")
        self.assertEqual(decode_subtitle_bytes(raw8), "مرحبا")


class TestSubtitleCancelAndDigits(unittest.TestCase):
    def test_clear_choice_unlinks_film(self):
        import os, tempfile
        from MultiPortalPlayer.player.subtitles import (
            save_subtitle_choice, load_subtitle_choice, clear_subtitle_choice)
        with tempfile.TemporaryDirectory() as d:
            sub_dir = os.path.join(d, "subtitles"); os.makedirs(sub_dir)
            srt = os.path.join(sub_dir, "film_ar.srt")
            with open(srt, "w", encoding="utf-8") as fh:
                fh.write("1\n00:00:01,000 --> 00:00:02,000\nمرحبا\n")
            self.assertTrue(save_subtitle_choice(d, "Some Film", 2024, "ar", srt))
            self.assertTrue(clear_subtitle_choice(d, "some film", None))
            self.assertIsNone(load_subtitle_choice(d, "Some Film", 2024))
            self.assertFalse(clear_subtitle_choice(d, "Some Film", 2024))

    def test_step_setting_clamps_at_ends(self):
        import tempfile, app_settings
        with tempfile.TemporaryDirectory() as d:
            app_settings._cache.clear()
            self.assertEqual(app_settings.step_sub_setting(d, "sub_size", 1), "large")
            self.assertEqual(app_settings.step_sub_setting(d, "sub_size", -1), "medium")
            for _ in range(6):
                value = app_settings.step_sub_setting(d, "sub_size", -1)
            self.assertEqual(value, "small")  # لا التفاف عند الطرف
            self.assertEqual(app_settings.step_sub_setting(d, "sub_pos", -1), 0)
            self.assertEqual(app_settings.step_sub_setting(d, "sub_pos", 1), 1)

    def test_digit_controls_and_cancel(self):
        import os, tempfile
        from MultiPortalPlayer import app_settings
        from MultiPortalPlayer.ui.player_screen import ChannelPlayerScreen
        from MultiPortalPlayer.player.subtitles import (
            save_subtitle_choice, load_subtitle_choice)

        class Item:
            name = "Some Film 2024"
            kind = "movie"
            group = ""; category_name = ""; number = 1
        with tempfile.TemporaryDirectory() as d:
            app_settings._cache.clear()
            sub_dir = os.path.join(d, "subtitles"); os.makedirs(sub_dir)
            srt = os.path.join(sub_dir, "film_ar.srt")
            with open(srt, "w", encoding="utf-8") as fh:
                fh.write("1\n00:00:01,000 --> 00:00:02,000\nمرحبا\n")
            save_subtitle_choice(d, "Some Film", 2024, "ar", srt)
            player = ChannelPlayerScreen(None, None, [Item()], 0)
            player._data_dir = lambda: d
            player._sub_cues = [(0, 2000, "مرحبا")]
            player._sub_digit(6); player._sub_digit(6)
            self.assertEqual(player._sub_delay_ms, 1000)
            player._sub_digit(4)
            self.assertEqual(player._sub_delay_ms, 500)
            player._sub_digit(0)
            self.assertEqual(player._sub_delay_ms, 0)
            player._sub_digit(3)
            self.assertEqual(app_settings.load_settings(d)["sub_size"], "large")
            player._sub_digit(1)
            self.assertEqual(app_settings.load_settings(d)["sub_size"], "medium")
            player._sub_digit(2)
            self.assertEqual(app_settings.load_settings(d)["sub_color"], "yellow")
            player._sub_digit(9)
            self.assertEqual(app_settings.load_settings(d)["sub_pos"], 1)
            player._sub_digit(7)
            self.assertEqual(app_settings.load_settings(d)["sub_pos"], 0)
            # الرقم الخام 8 (كود 9) أثناء فيلم يلغي ويفك الارتباط
            self.assertEqual(player._on_raw_key(9, 0), 1)
            self.assertEqual(player._sub_cues, [])
            self.assertIsNone(load_subtitle_choice(d, "Some Film", 2024))
