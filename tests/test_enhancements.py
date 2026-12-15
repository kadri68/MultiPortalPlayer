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
