# -*- coding: utf-8 -*-
"""اختبارات استيراد TXT: صيغ حسابات Xtream/Stalker، اقتباس، تكرار، حدود حجم."""
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer import config_loader as cl  # noqa: E402
from MultiPortalPlayer.models import SourceType  # noqa: E402


def one(line):
    srcs = cl.parse_txt_sources(line)
    assert len(srcs) == 1, (line, srcs)
    return srcs[0]


class TestXtreamTxtForms(unittest.TestCase):
    def test_get_php_url_is_xtream_not_m3u(self):
        s = one("http://srv.example:8080/get.php?username=u1&password=p1&type=m3u_plus&output=ts")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://srv.example:8080")
        self.assertEqual(s.username, "u1")
        self.assertEqual(s.password, "p1")

    def test_player_api_url_with_path_prefix(self):
        s = one("https://srv.example/panel/player_api.php?username=u2&password=p2")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "https://srv.example/panel")
        self.assertEqual((s.username, s.password), ("u2", "p2"))

    def test_get_php_without_scheme(self):
        s = one("srv.example:8080/get.php?username=u&password=p")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://srv.example:8080")

    def test_get_php_in_pipe_and_kv(self):
        s = one("My Xtream | http://srv.example/get.php?username=u&password=p&type=m3u")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.name, "My Xtream")
        self.assertEqual(s.username, "u")
        s = one("name=X, type=m3u, url=http://srv.example/get.php?username=u&password=p")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://srv.example")
        self.assertEqual(s.password, "p")

    def test_host_user_pass_adds_http(self):
        s = one("host.example:8080|user3|pass3")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://host.example:8080")
        self.assertEqual((s.username, s.password), ("user3", "pass3"))

    def test_host_user_pass_with_scheme_and_name(self):
        s = one("http://host.example:8080|user4|pass4")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.username, "user4")
        s = one("My Server|host.example:8080|user5|pass5")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.name, "My Server")
        self.assertEqual(s.url, "http://host.example:8080")
        self.assertEqual(s.password, "pass5")

    def test_xtream_short_pipe_with_type(self):
        s = one("xtream | http://x.example | u | p")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual((s.username, s.password), ("u", "p"))
        self.assertIsNone(s.mac)

    def test_get_php_in_json_dict(self):
        s = cl.source_from_dict({
            "name": "J", "type": "m3u",
            "url": "http://srv.example:8080/get.php?username=u&password=p&type=m3u_plus",
        })
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://srv.example:8080")
        self.assertEqual((s.username, s.password), ("u", "p"))


class TestStalkerTxtForms(unittest.TestCase):
    def test_portal_mac(self):
        s = one("http://portal.example/c|00:1A:79:AA:BB:CC")
        self.assertIs(s.type, SourceType.STALKER)
        self.assertEqual(s.url, "http://portal.example/c")
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")

    def test_mac_portal(self):
        s = one("00:1A:79:AA:BB:CC|portal.example/c")
        self.assertIs(s.type, SourceType.STALKER)
        self.assertEqual(s.url, "http://portal.example/c")
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")


class TestEmptyPipeFields(unittest.TestCase):
    def test_empty_fields_keep_positions_xtream(self):
        s = one("Xtream Empty | xtream | http://x.example |  |  |  | USER | PASS")
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertIsNone(s.mac)
        self.assertIsNone(s.token)
        self.assertIsNone(s.profile)
        self.assertEqual((s.username, s.password), ("USER", "PASS"))

    def test_empty_fields_keep_positions_stalker_epg(self):
        s = one("Stalker Pipe | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC "
                "| TOKEN | profile1 |  |  | http://epg.example/x.xml")
        self.assertIsNone(s.username)
        self.assertIsNone(s.password)
        self.assertEqual(s.epg_url, "http://epg.example/x.xml")


class TestQuotedKeyValues(unittest.TestCase):
    def test_quoted_name_keeps_comma_hash_spaces(self):
        s = one('name="My, Portal #1", type=stalker, portal=http://x.example/c, '
                'mac=00:1A:79:AA:BB:CC # trailing comment')
        self.assertEqual(s.name, "My, Portal #1")
        self.assertIs(s.type, SourceType.STALKER)
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")

    def test_quoted_password_keeps_hash_comma_spaces(self):
        s = one("name='A # B' type=xtream server=http://x.example username=u "
                "password='p # , x' # trailing")
        self.assertEqual(s.name, "A # B")
        self.assertEqual(s.password, "p # , x")

    def test_quoted_pipe_in_name(self):
        s = one('name="A|B", type=m3u, url=http://x.example/list.m3u8')
        self.assertEqual(s.name, "A|B")
        self.assertIs(s.type, SourceType.M3U)

    def test_inline_comment_still_stripped(self):
        s = one("http://x.example/c   # بوابة")
        self.assertEqual(s.url, "http://x.example/c")


class TestDeduplication(unittest.TestCase):
    def test_dedup_includes_credentials(self):
        text = "\n".join([
            "host.example:8080|u1|p1",
            "host.example:8080|u1|p1",   # تكرار تام
            "host.example:8080|u1|p2",   # كلمة مرور مختلفة
            "host.example:8080|u2|p1",   # مستخدم مختلف
            "http://portal.example/c|00:1A:79:AA:BB:CC",
        ])
        srcs = cl.deduplicate_sources(cl.parse_txt_sources(text))
        self.assertEqual(len(srcs), 4)

    def test_dedup_includes_token_and_profile(self):
        a = one("P | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC | T1 | prof1")
        b = one("P | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC | T2 | prof1")
        c = one("P | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC | T1 | prof2")
        d = one("P | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC | T1 | prof1")
        self.assertEqual(len(cl.deduplicate_sources([a, b, c, d])), 3)
        # معرّفات مختلفة لحسابات مختلفة على نفس المضيف
        self.assertNotEqual(a.id, b.id)


class TestConfigFileLimit(unittest.TestCase):
    def test_oversized_config_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sources.txt")
            with open(path, "wb") as fh:
                fh.write(b"#")
                fh.truncate(cl.MAX_CONFIG_FILE_BYTES + 1)
            with self.assertRaises(ValueError):
                cl.load_sources_from_txt(path)

    def test_examples_file_parses(self):
        srcs = cl.load_sources_from_txt(os.path.join(PROJECT_ROOT, "examples", "sources.txt"))
        self.assertGreaterEqual(len(srcs), 10)
        kinds = {s.type for s in srcs}
        self.assertEqual(kinds, {SourceType.STALKER, SourceType.XTREAM, SourceType.M3U})


if __name__ == "__main__":
    unittest.main()
