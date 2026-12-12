# -*- coding: utf-8 -*-
"""اختبارات m3u_parser (M3U / M3U8 + HLS)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer import m3u_parser as mp  # noqa: E402
from mock_server import MockHTTPServer  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

SAMPLE = """#EXTM3U url-tvg="http://epg.example/guide.xml" x-tvg-url="http://epg2.example/x.xml" tvg-shift="1"
#EXTINF:-1 tvg-id="ch1" tvg-name="Channel One" tvg-logo="http://img/1.png" group-title="News" tvg-chno="1",Channel One HD
#EXTVLCOPT:http-user-agent=MyAgent
#EXTVLCOPT:http-referrer=http://ref/
http://stream.example/1.m3u8
#EXTINF:-1 tvg-id="ch2" group-title="Sports" tvg-logo="http://img/2.png",Sports , TV
http://stream.example/2.m3u8
#EXTGRP:Movies
#EXTINF:3600,A Movie, with comma
#EXTHTTP:{"User-Agent":"X","Referer":"http://r"}
#KODIPROP:inputstream.adaptive.stream_headers=K=V&J=W
http://stream.example/movie.mp4
#EXTINF:-1,No Group Channel
http://stream.example/3.m3u8
"""


class TestM3UParsing(unittest.TestCase):
    def setUp(self):
        self.pl = mp.parse_m3u(SAMPLE)

    def test_header_attrs_and_epg(self):
        self.assertEqual(self.pl.kind, mp.M3UKind.CHANNELS)
        self.assertEqual(self.pl.header_attrs.get("url-tvg"), "http://epg.example/guide.xml")
        self.assertIn("http://epg.example/guide.xml", self.pl.epg_urls)
        self.assertIn("http://epg2.example/x.xml", self.pl.epg_urls)

    def test_count(self):
        self.assertEqual(self.pl.count, 4)

    def test_first_entry(self):
        e = self.pl.entries[0]
        self.assertEqual(e.name, "Channel One HD")
        self.assertEqual(e.url, "http://stream.example/1.m3u8")
        self.assertEqual(e.tvg_id, "ch1")
        self.assertEqual(e.tvg_name, "Channel One")
        self.assertEqual(e.logo, "http://img/1.png")
        self.assertEqual(e.group, "News")
        self.assertEqual(e.channel_number, "1")
        self.assertEqual(e.duration, -1.0)
        self.assertEqual(e.headers.get("User-Agent"), "MyAgent")
        self.assertEqual(e.headers.get("Referer"), "http://ref/")

    def test_groups_extraction(self):
        self.assertIn("News", self.pl.groups)
        self.assertIn("Sports", self.pl.groups)
        self.assertIn("Movies", self.pl.groups)
        self.assertEqual(len(self.pl.groups), len(set(self.pl.groups)))  # فريدة

    def test_extgrp(self):
        movie = self.pl.entries[2]
        self.assertEqual(movie.group, "Movies")

    def test_comma_in_title(self):
        self.assertEqual(self.pl.entries[2].name, "A Movie, with comma")
        self.assertEqual(self.pl.entries[1].name, "Sports , TV")

    def test_duration(self):
        self.assertEqual(self.pl.entries[2].duration, 3600.0)

    def test_exthttp_and_kodiprop(self):
        e = self.pl.entries[2]
        self.assertEqual(e.headers.get("User-Agent"), "X")
        self.assertEqual(e.headers.get("Referer"), "http://r")
        self.assertEqual(e.kodi_props.get("inputstream.adaptive.stream_headers"), "K=V&J=W")
        self.assertEqual(e.headers.get("K"), "V")  # استُخرجت من stream_headers

    def test_groups_map(self):
        gm = self.pl.groups_map()
        self.assertIn("News", gm)
        self.assertEqual(len(gm["Movies"]), 1)

    def test_crlf_and_bom(self):
        text = "\ufeff#EXTM3U\r\n#EXTINF:-1,Ch\r\nhttp://x\r\n"
        pl = mp.parse_m3u(text)
        self.assertEqual(pl.count, 1)
        self.assertEqual(pl.entries[0].name, "Ch")
        self.assertEqual(pl.entries[0].url, "http://x")

    def test_url_only_line(self):
        pl = mp.parse_m3u("#EXTM3U\nhttp://x/stream\n")
        self.assertEqual(pl.count, 1)
        self.assertEqual(pl.entries[0].url, "http://x/stream")


class TestHLS(unittest.TestCase):
    def test_hls_master(self):
        text = (
            "#EXTM3U\n"
            "#EXT-X-STREAM-INF:BANDWIDTH=1280000,RESOLUTION=720x404,CODECS=\"avc1.4d401f,mp4a.40.2\"\n"
            "http://x/720p.m3u8\n"
            "#EXT-X-STREAM-INF:BANDWIDTH=640000,RESOLUTION=480x270\n"
            "http://x/480p.m3u8\n"
        )
        pl = mp.parse_m3u(text)
        self.assertEqual(pl.kind, mp.M3UKind.HLS_MASTER)
        self.assertEqual(len(pl.variants), 2)
        self.assertEqual(pl.variants[0].bandwidth, 1280000)
        self.assertEqual(pl.variants[0].resolution, "720x404")
        self.assertEqual(pl.variants[0].url, "http://x/720p.m3u8")
        self.assertEqual(pl.entries, [])  # المتغيّرات ليست قنوات

    def test_hls_media(self):
        text = (
            "#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:0\n"
            "#EXTINF:6.0,\nseg0.ts\n#EXTINF:6.0,\nseg1.ts\n#EXT-X-ENDLIST\n"
        )
        pl = mp.parse_m3u(text)
        self.assertEqual(pl.kind, mp.M3UKind.HLS_MEDIA)


class TestFileLoading(unittest.TestCase):
    def test_parse_m3u_file(self):
        pl = mp.parse_m3u_file(os.path.join(FIXTURES, "playlist.m3u"))
        self.assertGreaterEqual(pl.count, 1)
        self.assertEqual(pl.kind, mp.M3UKind.CHANNELS)

    def test_to_sources(self):
        pl = mp.parse_m3u(SAMPLE)
        srcs = mp.to_sources(pl, source_name="Test", source_id="s1")
        self.assertEqual(len(srcs), pl.count)
        self.assertEqual(srcs[0].name, "Channel One HD")
        self.assertEqual(srcs[0].extra.get("group"), "News")


class TestHelpers(unittest.TestCase):
    def test_parse_attributes(self):
        attrs = mp.parse_attributes('tvg-id="a" group-title=News tvg-logo=\'x\' radio=true')
        self.assertEqual(attrs["tvg-id"], "a")
        self.assertEqual(attrs["group-title"], "News")
        self.assertEqual(attrs["tvg-logo"], "x")
        self.assertEqual(attrs["radio"], "true")

    def test_parse_extinf(self):
        dur, attrs, title = mp.parse_extinf('#EXTINF:-1 tvg-id="x" group-title="G",The Title')
        self.assertEqual(dur, -1.0)
        self.assertEqual(attrs["tvg-id"], "x")
        self.assertEqual(attrs["group-title"], "G")
        self.assertEqual(title, "The Title")

    def test_radio_flag(self):
        pl = mp.parse_m3u('#EXTM3U\n#EXTINF:-1 radio="true",Radio FM\nhttp://x\n')
        self.assertTrue(pl.entries[0].radio)


class TestLoadM3ULimits(unittest.TestCase):
    def test_non_http_scheme_rejected(self):
        for url in ("ftp://x.example/list.m3u", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                mp.load_m3u(url)

    def test_local_file_size_limit(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "big.m3u")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n" + "#EXTINF:-1,X\nhttp://x/1\n" * 100)
            with mock.patch.object(mp, "MAX_M3U_BYTES", 64):
                with self.assertRaises(ValueError):
                    mp.load_m3u(path)


    def test_http_size_limit_and_scheme_ok(self):
        body = "#EXTM3U\n" + "#EXTINF:-1,X\nhttp://x/1\n" * 100
        with MockHTTPServer(lambda req, raw: (200, body.encode(), {})) as srv:
            pl = mp.load_m3u(srv.base_url + "/list.m3u")
            self.assertEqual(pl.count, 100)
            with mock.patch.object(mp, "MAX_M3U_BYTES", 64):
                with self.assertRaises(ValueError):
                    mp.load_m3u(srv.base_url + "/list.m3u")

if __name__ == "__main__":
    unittest.main()
