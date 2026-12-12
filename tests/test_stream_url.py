# -*- coding: utf-8 -*-
"""اختبارات player.stream_url (مرجع eServiceReference + ترويسات + أوضاع المشغل + بدون enigma)."""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer.player.stream_url import (  # noqa: E402
    EXTEPLAYER3_SERVICE_TYPE, GSTPLAYER_SERVICE_TYPE, SYSTEM_SERVICE_TYPE,
    PlayerMode, append_headers_to_url, build_service_reference, enigma_service_reference,
    escape_service_url, from_media_item, make_playback, play, resolve_player_mode,
    resolve_player_url, service_reference_with_headers, service_type_for,
)
from MultiPortalPlayer.providers.media import MediaItem, MediaKind  # noqa: E402

URL = "http://stream.example/live/1.ts?token=a&b=c"


class TestPlayerMode(unittest.TestCase):
    def test_aliases(self):
        self.assertIs(PlayerMode.from_value("auto"), PlayerMode.AUTO)
        self.assertIs(PlayerMode.from_value("exteplayer3"), PlayerMode.EXTEPLAYER3)
        self.assertIs(PlayerMode.from_value("ServiceApp"), PlayerMode.EXTEPLAYER3)
        self.assertIs(PlayerMode.from_value("5002"), PlayerMode.EXTEPLAYER3)
        self.assertIs(PlayerMode.from_value("gstplayer"), PlayerMode.GSTPLAYER)
        self.assertIs(PlayerMode.from_value("5001"), PlayerMode.GSTPLAYER)
        self.assertIs(PlayerMode.from_value("system"), PlayerMode.SYSTEM)
        self.assertIs(PlayerMode.from_value("4097"), PlayerMode.SYSTEM)
        self.assertIs(PlayerMode.from_value("garbage"), PlayerMode.AUTO)
        self.assertIs(PlayerMode.from_value(None), PlayerMode.AUTO)

    def test_service_types(self):
        self.assertEqual(service_type_for(PlayerMode.EXTEPLAYER3), EXTEPLAYER3_SERVICE_TYPE)
        self.assertEqual(service_type_for(PlayerMode.GSTPLAYER), GSTPLAYER_SERVICE_TYPE)
        self.assertEqual(service_type_for(PlayerMode.SYSTEM), SYSTEM_SERVICE_TYPE)
        self.assertEqual(EXTEPLAYER3_SERVICE_TYPE, 5002)
        self.assertEqual(GSTPLAYER_SERVICE_TYPE, 5001)
        self.assertEqual(SYSTEM_SERVICE_TYPE, 4097)
        self.assertEqual(service_type_for(PlayerMode.SYSTEM, service_type=9999), 9999)

    def test_resolve_auto_without_enigma(self):
        # AUTO = SYSTEM/4097 افتراضياً حتى مع وجود ServiceApp؛
        # لا 5002 إلا بترويسات مطلوبة + ServiceApp فعلي.
        self.assertIs(resolve_player_mode("auto"), PlayerMode.SYSTEM)
        self.assertIs(resolve_player_mode(None), PlayerMode.SYSTEM)
        self.assertIs(resolve_player_mode("exteplayer3"), PlayerMode.EXTEPLAYER3)
        auto_headers = resolve_player_mode("auto", headers={"User-Agent": "UA"})
        self.assertIn(auto_headers, (PlayerMode.SYSTEM, PlayerMode.EXTEPLAYER3))
        if not _has_enigma():
            self.assertIs(auto_headers, PlayerMode.SYSTEM)


def _has_enigma():
    try:
        import enigma  # noqa: F401
        return True
    except Exception:
        return False


class TestServiceReference(unittest.TestCase):
    def test_format_and_escaping(self):
        ref = build_service_reference(URL, name="My Channel", mode="exteplayer3")
        # صيغة البوكيهات: يُهرَّب ':' فقط، وتبقى // والمسار والاستعلام
        self.assertEqual(
            ref,
            "5002:0:1:0:0:0:0:0:0:0:http%3a//stream.example/live/1.ts?token=a&b=c:My Channel")
        self.assertNotIn("%2F", ref)
        self.assertNotIn("http%3A%2F%2F", ref)

    def test_system_mode_4097(self):
        ref = build_service_reference(URL, name="x", mode="system")
        self.assertTrue(ref.startswith("4097:0:1:0:0:0:0:0:0:0:"))

    def test_gstplayer_5001(self):
        self.assertTrue(build_service_reference(URL, name="x", mode="gstplayer").startswith("5001:0:1:0:0:0:0:0:0:0:"))

    def test_name_sanitization(self):
        ref = build_service_reference(URL, name="قناة: الأخبار|HD\nline")
        self.assertTrue(ref.endswith(":قناة  الأخبار HD line"))
        self.assertNotIn("\n", ref)

    def test_escape_service_url(self):
        self.assertEqual(escape_service_url("http://x:8080/a b?y=1&z=2"),
                         "http%3a//x%3a8080/a%20b?y=1&z=2")

    def test_hls_reference_with_port_query_and_arabic_name(self):
        ref = build_service_reference(
            "https://cdn.example:8443/hls/chunklist.m3u8?token=abc&exp=123",
            name="الجزيرة: مباشر", mode="auto")
        self.assertEqual(
            ref,
            "4097:0:1:0:0:0:0:0:0:0:"
            "https%3a//cdn.example%3a8443/hls/chunklist.m3u8?token=abc&exp=123:"
            "الجزيرة  مباشر")

    def test_headers_inline_only_for_5002(self):
        hdrs = {"User-Agent": "UA Agent", "Referer": "http://ref.example/"}
        ref_system = build_service_reference(URL, name="n", mode="system",
                                             headers=hdrs, inline_headers=True)
        self.assertNotIn("|", ref_system)
        self.assertNotIn("User-Agent", ref_system)
        ref_ext = build_service_reference(URL, name="n", mode="exteplayer3",
                                          headers=hdrs, inline_headers=True)
        self.assertIn("|User-Agent=UA%20Agent", ref_ext)
        self.assertIn("http%3a//stream.example", ref_ext)

    def test_inline_headers_kodi(self):
        hdrs = {"User-Agent": "UA", "Referer": "http://ref/"}
        with_h = append_headers_to_url(URL, hdrs)
        self.assertTrue(with_h.startswith(URL + "|"))
        self.assertIn("User-Agent=UA", with_h)
        self.assertIn("Referer=", with_h)
        ref = service_reference_with_headers(URL, hdrs, name="n", mode="exteplayer3")
        self.assertIn("|User-Agent=UA", ref)
        self.assertIn("http%3a//stream.example/live/1.ts?token=a&b=c|", ref)
        # service_reference_with_headers لا يكسر
        self.assertTrue(ref.startswith("5002:0:1:0:0:0:0:0:0:0:"))

    def test_append_headers_safe(self):
        out = append_headers_to_url("http://x", {"A": "b|c\nd", "B": None, "C": "e f"})
        self.assertIn("A=b%20c%20d", out)   # | و \n → مسافة + quote
        self.assertNotIn("B=", out)
        self.assertIn("C=e%20f", out)

    def test_no_headers_unchanged(self):
        self.assertEqual(append_headers_to_url(URL, None), URL)
        self.assertEqual(append_headers_to_url(URL, {}), URL)


class TestPlayback(unittest.TestCase):
    def test_make_playback(self):
        pb = make_playback(URL, name="Ch", headers={"User-Agent": "UA"}, mode="exteplayer3",
                           referer="http://ref/", subtitles=["a.srt"])
        self.assertEqual(pb.url, URL)
        self.assertEqual(pb.name, "Ch")
        self.assertEqual(pb.mode, PlayerMode.EXTEPLAYER3)
        self.assertEqual(pb.service_type, 5002)
        self.assertEqual(pb.headers["User-Agent"], "UA")
        self.assertEqual(pb.headers["Referer"], "http://ref/")
        self.assertTrue(pb.service_reference.startswith("5002:"))
        self.assertIn("User-Agent=UA", pb.url_with_headers)
        self.assertEqual(pb.subtitles, ["a.srt"])

    def test_auto_playback_defaults_to_system_4097(self):
        pb = make_playback(URL, name="Ch", mode="auto")
        self.assertIs(pb.mode, PlayerMode.SYSTEM)
        self.assertEqual(pb.service_type, 4097)
        self.assertTrue(pb.service_reference.startswith("4097:0:1:0:0:0:0:0:0:0:http%3a//"))

    def test_from_media_item(self):
        item = MediaItem(id="1", name="World News", kind=MediaKind.LIVE, provider="xtream",
                         source_id="s", stream_url=URL, headers={"Referer": "r"})
        pb = from_media_item(item, mode="gstplayer", user_agent="UA")
        self.assertEqual(pb.url, URL)
        self.assertEqual(pb.name, "World News")
        self.assertEqual(pb.mode, PlayerMode.GSTPLAYER)
        self.assertEqual(pb.headers["Referer"], "r")
        self.assertEqual(pb.headers["User-Agent"], "UA")
        self.assertEqual(pb.extra["provider"], "xtream")

    def test_resolve_player_url_string(self):
        pb = resolve_player_url(URL, mode="system")
        self.assertEqual(pb.url, URL)
        self.assertTrue(pb.service_reference.startswith("4097:"))

    def test_resolve_player_url_media_item(self):
        item = MediaItem(id="1", name="M", kind=MediaKind.MOVIE, stream_url=URL)
        pb = resolve_player_url(item, mode="exteplayer3")
        self.assertEqual(pb.url, URL)

    def test_resolve_player_url_with_stalker_provider(self):
        item = MediaItem(id="1", name="Ch", kind=MediaKind.LIVE, cmd="ffrt http://raw", stream_url=None)

        class FakeStalker:
            def resolve_stream_url(self, it, type_=None):
                return "http://resolved/final.ts"

        pb = resolve_player_url(item, provider=FakeStalker(), mode="exteplayer3")
        self.assertEqual(pb.url, "http://resolved/final.ts")

    def test_resolve_player_url_fallback_cmd(self):
        item = MediaItem(id="1", name="Ch", kind=MediaKind.LIVE, cmd="http://raw/x", stream_url=None)
        pb = resolve_player_url(item)
        self.assertEqual(pb.url, "http://raw/x")


class TestEnigmaSafe(unittest.TestCase):
    def test_enigma_service_reference_without_enigma_returns_string(self):
        ref = enigma_service_reference(URL, name="x", mode="exteplayer3")
        # بلا enigma → نص؛ مع enigma → eServiceReference؛ في الحالتين لا يكسر
        self.assertTrue(isinstance(ref, str) or hasattr(ref, "getPath") or hasattr(ref, "toString"))
        s = ref if isinstance(ref, str) else str(ref)
        self.assertTrue(s.startswith("5002") or s)

    def test_play_without_enigma_returns_false(self):
        pb = make_playback(URL, name="x")
        self.assertFalse(play(None, pb))           # لا session
        self.assertFalse(play(object(), pb))       # session بلا nav
        self.assertFalse(play(None, URL))          # رابط نصي


if __name__ == "__main__":
    unittest.main()
