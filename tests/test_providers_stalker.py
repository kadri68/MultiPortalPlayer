# -*- coding: utf-8 -*-
"""اختبارات StalkerProvider بخادم وهمي."""
import json
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.providers import StalkerProvider  # noqa: E402
from MultiPortalPlayer.providers.errors import ProviderError  # noqa: E402
from MultiPortalPlayer.providers.media import MediaKind  # noqa: E402
from MultiPortalPlayer.providers.stalker import extract_stream_url  # noqa: E402
from mock_server import MockHTTPServer  # noqa: E402

MAC = "00:1A:79:AA:BB:CC"


def stalker_responder(req, raw):
    q = req["query"]
    type_ = q.get("type")
    action = q.get("action")
    if type_ == "stb" and action == "handshake":
        body = {"js": {"token": "TOK123", "random": "x"}}
    elif type_ == "stb" and action == "get_profile":
        body = {"js": {"mac": q.get("mac"), "name": "MAG250", "status": 1, "profile": q.get("profile"),
                       "stb_type": "MAG250", "timezone": "Europe/London"}}
    elif type_ == "itv" and action == "get_genres":
        body = {"js": [{"id": "1", "title": "News"}, {"id": "2", "title": "Sports"}]}
    elif type_ == "itv" and action == "get_ordered_list":
        body = {"js": {"total_items": 1, "max_page_items": 14, "data": [
            {"id": "10", "name": "World News", "number": "1", "cmd": "ffrt http://stream/10",
             "tv_genre_id": "1", "xmltv_id": "world.news", "logo": "http://img/1.png", "status": 1}]}}
    elif type_ == "itv" and action == "get_all_channels":
        body = {"js": [{"id": "10", "name": "World News", "cmd": "http://stream/10"}]}
    elif action == "create_link":
        body = {"js": {"cmd": "http://stream/final/10.ts ", "id": "10"}}
    elif type_ == "vod" and action == "get_categories":
        body = {"js": [{"id": "5", "title": "Movies"}]}
    elif type_ == "vod" and action == "get_ordered_list":
        body = {"js": {"total_items": 1, "data": [
            {"id": "99", "name": "Film", "cmd": "http://vod/99", "category_id": "5", "category_name": "Movies",
             "screenshot_uri": "http://img/f.png", "year": "2020", "rating_imdb": "7.4", "time": "1:30:00",
             "description": "A film"}]}}
    elif type_ == "series" and action == "get_categories":
        body = {"js": [{"id": "7", "title": "Drama"}]}
    elif type_ == "series" and action == "get_ordered_list":
        if q.get("movie_id"):
            body = {"js": {"name": "Show", "category_id": "7", "screenshot_uri": "http://img/s.png",
                           "seasons": [{"season": 1, "name": "S1", "episodes": [
                               {"id": "e1", "number": 1, "name": "Pilot", "cmd": "http://s/e1", "time": "22:00"},
                               {"id": "e2", "number": 2, "name": "Second", "cmd": "http://s/e2"}]}]}}
        else:
            body = {"js": {"total_items": 1, "data": [
                {"id": "77", "name": "Show", "screenshot_uri": "http://img/s.png", "category_id": "7"}]}}
    else:
        body = {"js": []}
    return 200, json.dumps(body).encode(), {}


def make_provider(srv, **kw):
    src = Source(name="S", type=SourceType.STALKER, url=srv.base_url + "/c", mac=MAC,
                 token=None, profile="1", **kw.pop("source_kw", {}))
    return StalkerProvider(src, timeout=5, retries=0, **kw)


class TestStalker(unittest.TestCase):
    def test_load_url_resolution(self):
        for portal, expected in [
            ("http://x/c", "http://x/server/load.php"),
            ("http://x", "http://x/server/load.php"),
            ("http://x/", "http://x/server/load.php"),
            ("http://x/stalker_portal/c", "http://x/stalker_portal/server/load.php"),
            ("http://x/stalker_portal", "http://x/stalker_portal/server/load.php"),
            ("http://x/server/load.php", "http://x/server/load.php"),
            ("http://x/stalker_portal/server/load.php", "http://x/stalker_portal/server/load.php"),
        ]:
            src = Source(name="S", type=SourceType.STALKER, url=portal, mac=MAC)
            self.assertEqual(StalkerProvider(src).load_url, expected, portal)

    def test_mac_normalization(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://x", mac="00-1a-79-aa-bb-cc")
        self.assertEqual(StalkerProvider(src).mac, MAC)

    def test_handshake_gets_token(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            self.assertIsNone(p.token)
            p.handshake()
            self.assertEqual(p.token, "TOK123")
            # الترويسة تضم الـ token بعد الـ handshake
            self.assertEqual(p._headers()["Authorization"], "Bearer TOK123")

    def test_token_from_source(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://x/c", mac=MAC, token="PRE")
        self.assertEqual(StalkerProvider(src).token, "PRE")

    def test_headers_mac_cookie(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://x/c", mac=MAC)
        h = StalkerProvider(src)._headers()
        self.assertIn("mac=%s" % MAC, h["Cookie"])
        self.assertEqual(h["X-User-Agent"].split(";")[0], "Model: MAG250")

    def test_get_profile(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            prof = p.get_profile()
            self.assertEqual(prof["stb_type"], "MAG250")
            self.assertEqual(prof["mac"], MAC)
            self.assertEqual(prof["profile"], "1")

    def test_portal_info(self):
        with MockHTTPServer(stalker_responder) as srv:
            info = make_provider(srv).portal_info()
            self.assertEqual(info["token"], "***")  # مقنّع: آمن للعرض/السجل
            self.assertEqual(info["mac"], MAC)
            self.assertEqual(info["profile"]["name"], "MAG250")

    def test_live_categories(self):
        with MockHTTPServer(stalker_responder) as srv:
            cats = make_provider(srv).live_categories()
            self.assertEqual([c.name for c in cats], ["News", "Sports"])
            self.assertEqual(cats[0].kind, MediaKind.LIVE)

    def test_live_streams(self):
        with MockHTTPServer(stalker_responder) as srv:
            items = make_provider(srv).live_streams(category_id="1")
            self.assertEqual(len(items), 1)
            it = items[0]
            self.assertEqual(it.name, "World News")
            self.assertEqual(it.kind, MediaKind.LIVE)
            self.assertEqual(it.cmd, "ffrt http://stream/10")
            self.assertEqual(it.tvg_id, "world.news")
            self.assertEqual(it.number, 1)

    def test_all_channels(self):
        with MockHTTPServer(stalker_responder) as srv:
            self.assertEqual(make_provider(srv).all_channels()[0].name, "World News")

    def test_create_link(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            link = p.create_link("ffrt http://stream/10", type_="itv")
            self.assertEqual(link, "http://stream/final/10.ts")

    def test_resolve_stream_url(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            items = p.live_streams()
            url = p.resolve_stream_url(items[0])
            self.assertEqual(url, "http://stream/final/10.ts")

    def test_vod(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            self.assertEqual(p.vod_categories()[0].name, "Movies")
            vods = p.vod_streams(category_id="5")
            self.assertEqual(vods[0].kind, MediaKind.MOVIE)
            self.assertEqual(vods[0].name, "Film")
            self.assertEqual(vods[0].rating, 7.4)
            self.assertEqual(vods[0].duration, 5400.0)  # 1:30:00 → ثوانٍ
            self.assertEqual(vods[0].year, "2020")

    def test_series(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            self.assertEqual(p.series_categories()[0].name, "Drama")
            series = p.series(category_id="7")
            self.assertEqual(series[0].kind, MediaKind.SERIES)
            self.assertEqual(series[0].id, "77")

    def test_series_info(self):
        with MockHTTPServer(stalker_responder) as srv:
            s = make_provider(srv).series_info("77")
            self.assertEqual(s.name, "Show")
            self.assertEqual(len(s.seasons), 1)
            eps = s.seasons[0].episodes
            self.assertEqual(len(eps), 2)
            self.assertEqual(eps[0].title, "Pilot")
            self.assertEqual(eps[0].episode, 1)
            self.assertEqual(eps[0].stream_url, "http://s/e1")
            self.assertEqual(eps[0].duration, 1320.0)  # 22:00

    def test_missing_portal(self):
        with self.assertRaises(ProviderError):
            StalkerProvider(Source(name="S", type=SourceType.STALKER, url=None, mac=MAC))

    def test_async_call(self):
        with MockHTTPServer(stalker_responder) as srv:
            p = make_provider(srv)
            p.handshake()
            fut = p.call_async("live_streams", category_id="1")
            self.assertEqual(fut.result(timeout=5)[0].name, "World News")


class TestStalkerEndpointDiscovery(unittest.TestCase):
    def test_html_on_first_path_moves_to_next_and_caches(self):
        import tempfile

        def responder(req, raw):
            if req["path"] == "/server/load.php":
                return 200, b"<html><body>portal page</body></html>", {}
            return stalker_responder(req, raw)

        with tempfile.TemporaryDirectory() as d:
            with MockHTTPServer(responder) as srv:
                p = make_provider(srv, data_dir=d)
                self.assertTrue(p.authenticate())
                self.assertTrue(p.load_url.endswith("/portal.php"))
                # تسلسل الدخول: handshake ثم get_profile ببيانات MAG
                actions = [q.get("action") for _path, q, _h in srv.requests]
                self.assertIn("get_profile", actions)
                profile_q = [q for _path, q, _h in srv.requests
                             if q.get("action") == "get_profile"][0]
                for key in ("sn", "stb_type", "device_id", "signature",
                            "hw_version", "image_version"):
                    self.assertIn(key, profile_q)
                # المسار الناجح محفوظ للمرة التالية
                p2 = make_provider(srv, data_dir=d)
                self.assertTrue(p2.load_url.endswith("/portal.php"))


    def test_genres_html_after_handshake_moves_to_next_path(self):
        def responder(req, raw):
            if (req["path"] == "/server/load.php"
                    and req["query"].get("action") == "get_genres"):
                return 200, b"<html>blocked</html>", {}
            return stalker_responder(req, raw)

        with MockHTTPServer(responder) as srv:
            p = make_provider(srv)
            self.assertTrue(p.authenticate())
            categories = p.live_categories()
            self.assertEqual([c.name for c in categories],
                             ["News", "Sports"])
            self.assertTrue(p.load_url.endswith("/portal.php"))


class TestStalkerHelpers(unittest.TestCase):
    def test_extract_stream_url(self):
        self.assertEqual(extract_stream_url("ffrt http://x/y "), "http://x/y")
        self.assertEqual(extract_stream_url("ffmpeg http://x/y.ts"), "http://x/y.ts")
        self.assertEqual(extract_stream_url("http://x/y"), "http://x/y")
        self.assertIsNone(extract_stream_url(""))
        self.assertIsNone(extract_stream_url(None))
        self.assertEqual(extract_stream_url("rtsp://x/y"), "rtsp://x/y")


if __name__ == "__main__":
    unittest.main()
