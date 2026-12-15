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


class TestSmartStalkerExtract(unittest.TestCase):
    def extract(self, text):
        from MultiPortalPlayer.account_tools import smart_extract
        return smart_extract(text)

    def test_ip_host_without_scheme_same_line(self):
        srcs, report = self.extract("185.10.20.30:8080/c 00:1A:79:AA:BB:CC")
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.STALKER)
        self.assertEqual(srcs[0].url, "http://185.10.20.30:8080/c")
        self.assertEqual(srcs[0].mac, "00:1A:79:AA:BB:CC")
        self.assertEqual(report["incomplete"], 0)

    def test_mac_formats_and_portal_paths(self):
        cases = [
            ("00-1a-79-aa-bb-cc portal.example.com:8080/stalker_portal/c/",
             "http://portal.example.com:8080/stalker_portal/c"),
            ("host: portal.example.net\nmac: 001a.79aa.bbcc",
             "http://portal.example.net"),
            ("https://p.example/server/load.php 00.1A.79.AA.BB.CC",
             "https://p.example/server/load.php"),
            ("البوابة: srv.example.org:8080/c\nالماك: 00 1A 79 AA BB CC",
             "http://srv.example.org:8080/c"),
        ]
        for text, url in cases:
            srcs, _report = self.extract(text)
            self.assertEqual(len(srcs), 1, text)
            self.assertEqual(srcs[0].url, url)
            self.assertEqual(srcs[0].mac, "00:1A:79:AA:BB:CC")

    def test_one_portal_many_macs_and_many_portals_one_mac(self):
        srcs, _ = self.extract(
            "http://a.example/c\n00:1A:79:00:00:01\n"
            "001A79000002\n00:1A:79:00:00:03")
        self.assertEqual([s.mac[-2:] for s in srcs], ["01", "02", "03"])
        srcs, _ = self.extract(
            "http://a.example/c\nhttp://b.example/ministra\n"
            "MAC: 00:1A:79:AA:BB:CC")
        self.assertEqual([s.url for s in srcs],
                         ["http://a.example/c", "http://b.example/ministra"])

    def test_pairing_by_proximity_not_global_order(self):
        srcs, report = self.extract(
            "http://a.example/c 00:1A:79:00:00:0A\n"
            "http://b.example/c 00:1A:79:00:00:0B")
        self.assertEqual([(s.url, s.mac[-2:]) for s in srcs],
                         [("http://a.example/c", "0A"),
                          ("http://b.example/c", "0B")])
        self.assertEqual(report["incomplete"], 0)

    def test_xtream_and_m3u_not_converted_to_stalker(self):
        srcs, _ = self.extract(
            "http://x.example/get.php?username=u&password=p\n"
            "http://y.example/list.m3u8\n"
            "z.example:8080 00:1A:79:AA:BB:CC")
        self.assertEqual([s.type for s in srcs],
                         [SourceType.XTREAM, SourceType.STALKER])

    def test_web_page_sections_with_dates_and_blank_lines(self):
        # بنية صفحات Stalker: بوابة عنوان قسم، ثم MAC + تاريخ مفصولة
        # بأسطر فارغة، ثم بوابة جديدة، مع ضجيج صفحة حولها.
        srcs, report = self.extract(
            "Privacy policy Contact Us\n"
            "Smart STB Emu pro 13 - 12 - 2026\n\n"
            " http://portal-a.example:80/c/\n"
            "00:1A:79:00:00:01  March 23, 2027\n\n"
            "00:1A:79:00:00:02  June 6, 2027\n\n"
            "http://portal-b.example:8080/c/\n\n"
            "00:1A:79:00:00:03  December 28, 2026\n\n"
            "http://portal-c.example/stalker_portal/c/\n\n"
            "00:1A:79:00:00:04\n\n"
            "facebook twitter\nJanuary31 February28\n")
        self.assertEqual(
            [(s.url, s.mac[-2:]) for s in srcs],
            [("http://portal-a.example:80/c", "01"),
             ("http://portal-a.example:80/c", "02"),
             ("http://portal-b.example:8080/c", "03"),
             ("http://portal-c.example/stalker_portal/c", "04")])
        self.assertEqual(report["incomplete"], 0)
        # التاريخ بجانب MAC محفوظ كتاريخ صلاحية معروف.
        self.assertTrue(srcs[0].extra.get("expiry_hint"))
        self.assertFalse(srcs[3].extra.get("expiry_hint"))

    def test_stalker_expiry_found_nested_in_profile(self):
        from MultiPortalPlayer.account_tools import (
            find_expiry, parse_expiry_value)
        profile = {"js": {"profile": {"tariff": {
            "end_date": "2027-10-22"}}}}
        self.assertIsNotNone(find_expiry(profile))
        self.assertEqual(parse_expiry_value(1792627200000), 1792627200)
        self.assertIsNotNone(parse_expiry_value("22.10.2027"))


if __name__ == "__main__":
    unittest.main()


def test_code_lines_are_not_imported_as_sources():
    from config_loader import parse_source_line
    assert parse_source_line('print(f"Created: {out}") | stalker | http://x.example | 00:1A:79:00:00:01') is None
    assert parse_source_line('import os') is None


def test_smart_extract_messy_text():
    from account_tools import smart_extract, expiry_label
    text = """
    مرحبا هذه حساباتي
    http://srv1.example:8080/get.php?username=u1&password=p1&type=m3u
    وكررته http://srv1.example:8080/get.php?username=u1&password=p1
    البوابة http://portal.example:8080/c/ والماك 00:1A:79:11:22:33
    ماك وحيد 00:1A:79:44:55:66 بلا بوابة
    """
    sources, report = smart_extract(text)
    assert report["xtream"] == 1 and report["stalker"] == 1
    assert report["duplicates"] == 1 and report["incomplete"] >= 1
    assert "باقي" in expiry_label(2000000000, now=1900000000)
    assert "منتهي" in expiry_label(1000000000, now=1900000000)
