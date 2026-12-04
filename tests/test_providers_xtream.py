# -*- coding: utf-8 -*-
"""اختبارات XtreamProvider بخادم وهمي."""
import json
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.providers import XtreamProvider  # noqa: E402
from MultiPortalPlayer.providers.errors import AuthenticationError, ProviderError  # noqa: E402
from MultiPortalPlayer.providers.media import MediaKind  # noqa: E402
from mock_server import MockHTTPServer  # noqa: E402


def xtream_responder(req, raw):
    q = req["query"]
    action = q.get("action")
    if action is None:
        body = {
            "user_info": {"username": q.get("username"), "password": "x", "status": "Active",
                          "auth": 1, "max_connections": "1", "active_cons": "0"},
            "server_info": {"url": "127.0.0.1", "port": "80", "server_protocol": "http", "timezone": "UTC"},
        }
    elif action == "get_live_categories":
        body = [{"category_id": "1", "category_name": "News"}, {"category_id": "2", "category_name": "Sports"}]
    elif action == "get_live_streams":
        body = [{"num": 1, "name": "World News", "stream_type": "live", "stream_id": 101,
                 "stream_icon": "http://img/1.png", "epg_channel_id": "world.news", "category_id": "1",
                 "category_name": "News", "tv_archive": 0}]
    elif action == "get_short_epg":
        body = {"epg_listings": [{"title": "News", "start": "x", "end": "y"}]}
    elif action == "get_vod_categories":
        body = [{"category_id": "10", "category_name": "Movies"}]
    elif action == "get_vod_streams":
        body = [{"num": 1, "name": "Film", "stream_id": 555, "stream_icon": "http://img/f.png",
                 "category_id": "10", "rating": "7.5", "container_extension": "mkv", "added": "123"}]
    elif action == "get_vod_info":
        body = {"info": {"name": "Film", "movie_image": "http://img/f.png", "plot": "A film",
                         "genre": "Drama", "releasedate": "2020", "rating": "7.5", "duration_secs": "3600",
                         "container_extension": "mkv"},
                "movie_data": {"stream_id": 555, "name": "Film", "category_id": "10", "container_extension": "mkv"}}
    elif action == "get_series_categories":
        body = [{"category_id": "20", "category_name": "Drama"}]
    elif action == "get_series":
        body = [{"series_id": 77, "name": "Show", "cover": "http://img/s.png", "category_id": "20",
                 "rating": "8", "releaseDate": "2019", "genre": "Drama", "plot": "..."}]
    elif action == "get_series_info":
        body = {"info": {"name": "Show", "cover": "http://img/s.png", "genre": "Drama", "rating": "8",
                         "releaseDate": "2019", "category_id": "20"},
                "episodes": {
                    "1": [{"id": "1001", "episode_num": 1, "title": "Pilot", "container_extension": "mp4",
                           "season": 1, "info": {"plot": "first", "duration": "1800", "movie_image": "x"}},
                          {"id": "1002", "episode_num": 2, "title": "Second", "container_extension": "mp4", "season": 1}],
                    "2": [{"id": "2001", "episode_num": 1, "title": "S2E1", "container_extension": "mp4", "season": 2}],
                }}
    else:
        body = []
    return 200, json.dumps(body).encode(), {}


def make_provider(srv, **kw):
    src = Source(name="X", type=SourceType.XTREAM, url=srv.base_url, username="u", password="p")
    return XtreamProvider(src, timeout=5, retries=0, **kw)


class TestXtream(unittest.TestCase):
    def test_account_authenticate(self):
        with MockHTTPServer(xtream_responder) as srv:
            p = make_provider(srv)
            self.assertTrue(p.authenticate())
            self.assertEqual(p.user_info.get("username"), "u")
            self.assertEqual(p.server_info.get("server_protocol"), "http")

    def test_auth_failure(self):
        def bad(req, raw):
            return 200, json.dumps({"user_info": {"auth": 0, "status": "Disabled"}, "server_info": {}}).encode(), {}
        with MockHTTPServer(bad) as srv:
            p = make_provider(srv)
            with self.assertRaises(AuthenticationError):
                p.authenticate()

    def test_missing_credentials(self):
        src = Source(name="X", type=SourceType.XTREAM, url="http://x", username="u", password=None)
        with self.assertRaises((AuthenticationError, ProviderError)):
            XtreamProvider(src)

    def test_missing_server(self):
        src = Source(name="X", type=SourceType.XTREAM, url=None, username="u", password="p")
        with self.assertRaises(ProviderError):
            XtreamProvider(src)

    def test_live_categories(self):
        with MockHTTPServer(xtream_responder) as srv:
            cats = make_provider(srv).live_categories()
            self.assertEqual([c.name for c in cats], ["News", "Sports"])
            self.assertEqual(cats[0].id, "1")
            self.assertEqual(cats[0].kind, MediaKind.LIVE)

    def test_live_streams(self):
        with MockHTTPServer(xtream_responder) as srv:
            items = make_provider(srv).live_streams(category_id="1")
            self.assertEqual(len(items), 1)
            it = items[0]
            self.assertEqual(it.name, "World News")
            self.assertEqual(it.kind, MediaKind.LIVE)
            self.assertEqual(it.stream_id, "101")
            self.assertEqual(it.logo, "http://img/1.png")
            self.assertEqual(it.tvg_id, "world.news")
            self.assertEqual(it.number, 1)
            self.assertTrue(it.stream_url.endswith("/live/u/p/101.ts"))
            self.assertEqual(it.stream_url, make_provider(srv).live_url("101", ext="ts"))

    def test_short_epg(self):
        with MockHTTPServer(xtream_responder) as srv:
            epg = make_provider(srv).short_epg("101")
            self.assertEqual(epg[0]["title"], "News")

    def test_vod_categories_and_streams(self):
        with MockHTTPServer(xtream_responder) as srv:
            p = make_provider(srv)
            self.assertEqual(p.vod_categories()[0].name, "Movies")
            items = p.vod_streams(category_id="10")
            self.assertEqual(items[0].kind, MediaKind.MOVIE)
            self.assertEqual(items[0].container_extension, "mkv")
            self.assertTrue(items[0].stream_url.endswith("/movie/u/p/555.mkv"))

    def test_vod_info(self):
        with MockHTTPServer(xtream_responder) as srv:
            m = make_provider(srv).vod_info("555")
            self.assertEqual(m.name, "Film")
            self.assertEqual(m.description, "A film")
            self.assertEqual(m.genre, "Drama")
            self.assertEqual(m.duration, 3600.0)
            self.assertTrue(m.stream_url.endswith("/movie/u/p/555.mkv"))

    def test_series_categories_and_list(self):
        with MockHTTPServer(xtream_responder) as srv:
            p = make_provider(srv)
            self.assertEqual(p.series_categories()[0].name, "Drama")
            series = p.series(category_id="20")
            self.assertEqual(series[0].kind, MediaKind.SERIES)
            self.assertEqual(series[0].id, "77")
            self.assertEqual(series[0].name, "Show")

    def test_series_info_seasons_episodes(self):
        with MockHTTPServer(xtream_responder) as srv:
            s = make_provider(srv).series_info("77")
            self.assertEqual(s.name, "Show")
            self.assertEqual(len(s.seasons), 2)
            self.assertEqual(s.seasons[0].number, 1)
            self.assertEqual(len(s.seasons[0].episodes), 2)
            ep = s.seasons[0].episodes[0]
            self.assertEqual(ep.title, "Pilot")
            self.assertEqual(ep.episode, 1)
            self.assertTrue(ep.stream_url.endswith("/series/u/p/1001.mp4"))
            self.assertEqual(len(s.episodes), 3)  # مجموع الحلقات

    def test_stream_url_building(self):
        src = Source(name="X", type=SourceType.XTREAM, url="http://srv:8080/", username="user", password="pass")
        p = XtreamProvider(src)
        self.assertEqual(p.server, "http://srv:8080")
        self.assertEqual(p.live_url("5", ext="m3u8"), "http://srv:8080/live/user/pass/5.m3u8")
        self.assertEqual(p.vod_url("9", ext="avi"), "http://srv:8080/movie/user/pass/9.avi")
        self.assertEqual(p.series_url("3", ext="mkv"), "http://srv:8080/series/user/pass/3.mkv")
        self.assertTrue(p.live_url_legacy("5").endswith("/user/pass/5"))

    def test_async_live_streams(self):
        with MockHTTPServer(xtream_responder) as srv:
            p = make_provider(srv)
            fut = p.call_async("live_streams", category_id="1")
            items = fut.result(timeout=5)
            self.assertEqual(items[0].name, "World News")


if __name__ == "__main__":
    unittest.main()
