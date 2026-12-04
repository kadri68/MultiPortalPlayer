# -*- coding: utf-8 -*-
"""اختبارات config_loader (قراءة JSON/TXT + توحيد المصادر)."""
import json
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)

from MultiPortalPlayer import config_loader as cl  # noqa: E402
from MultiPortalPlayer.models import Source, SourceType, normalize_mac, is_valid_mac  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


class TestMacNormalization(unittest.TestCase):
    def test_colon_upper(self):
        self.assertEqual(normalize_mac("00-1a-79-aa-bb-cc"), "00:1A:79:AA:BB:CC")
        self.assertEqual(normalize_mac("001a79aabbcc"), "00:1A:79:AA:BB:CC")
        self.assertEqual(normalize_mac("00:1A:79:AA:BB:CC"), "00:1A:79:AA:BB:CC")
        self.assertEqual(normalize_mac("001a.79aa.bbcc"), "00:1A:79:AA:BB:CC")

    def test_invalid_kept(self):
        self.assertEqual(normalize_mac("not-a-mac"), "not-a-mac")
        self.assertFalse(is_valid_mac("not-a-mac"))
        self.assertTrue(is_valid_mac("00:1A:79:AA:BB:CC"))
        self.assertIsNone(normalize_mac(""))
        self.assertIsNone(normalize_mac(None))


class TestSourceType(unittest.TestCase):
    def test_aliases(self):
        self.assertIs(SourceType.from_value("ministra"), SourceType.STALKER)
        self.assertIs(SourceType.from_value("Stalker"), SourceType.STALKER)
        self.assertIs(SourceType.from_value("xtream_codes"), SourceType.XTREAM)
        self.assertIs(SourceType.from_value("Xtream Codes"), SourceType.XTREAM)
        self.assertIs(SourceType.from_value("m3u8"), SourceType.M3U)
        self.assertIs(SourceType.from_value(None), SourceType.UNKNOWN)
        self.assertIs(SourceType.from_value("whatever"), SourceType.UNKNOWN)


class TestJsonParsing(unittest.TestCase):
    def test_list(self):
        data = [
            {"name": "A", "type": "stalker", "portal": "http://a", "mac": "00-1a-79-aa-bb-cc"},
            {"name": "B", "type": "xtream", "server": "http://b", "username": "u", "password": "p"},
        ]
        srcs = cl.parse_json_sources(json.dumps(data))
        self.assertEqual(len(srcs), 2)
        self.assertIs(srcs[0].type, SourceType.STALKER)
        self.assertEqual(srcs[0].url, "http://a")
        self.assertEqual(srcs[0].mac, "00:1A:79:AA:BB:CC")
        self.assertIs(srcs[1].type, SourceType.XTREAM)
        self.assertEqual(srcs[1].url, "http://b")
        self.assertEqual(srcs[1].username, "u")

    def test_wrapped_sources_key(self):
        obj = {"sources": [{"name": "X", "url": "http://x/list.m3u"}]}
        srcs = cl.parse_json_sources(obj)
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.M3U)  # اكتشاف من الامتداد

    def test_wrapped_portals_key(self):
        obj = {"portals": [{"name": "P", "portal": "http://p", "mac": "00:1A:79:00:00:00", "token": "T", "profile": "1"}]}
        srcs = cl.parse_json_sources(obj)
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.STALKER)
        self.assertEqual(srcs[0].token, "T")
        self.assertEqual(srcs[0].profile, "1")

    def test_single_object(self):
        srcs = cl.parse_json_sources({"name": "Solo", "type": "m3u", "url": "http://x/y.m3u8"})
        self.assertEqual(len(srcs), 1)
        self.assertEqual(srcs[0].name, "Solo")

    def test_unknown_keys_go_to_extra(self):
        srcs = cl.parse_json_sources([{"name": "E", "url": "http://e", "custom_field": 42, "note": "hi"}])
        self.assertEqual(srcs[0].extra.get("custom_field"), 42)
        self.assertEqual(srcs[0].extra.get("note"), "hi")

    def test_disabled_flag(self):
        srcs = cl.parse_json_sources([{"name": "D", "url": "http://d", "enabled": False}])
        self.assertFalse(srcs[0].enabled)
        srcs2 = cl.parse_json_sources([{"name": "D", "url": "http://d", "disabled": True}])
        self.assertFalse(srcs2[0].enabled)

    def test_alias_fields(self):
        srcs = cl.parse_json_sources([{
            "name": "A", "portal": "http://x", "mac_address": "00:1A:79:AA:BB:CC",
            "access_token": "tok", "profile_id": "7", "user": "u", "pass": "p", "epg": "http://epg",
        }])
        s = srcs[0]
        self.assertEqual(s.url, "http://x")
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")
        self.assertEqual(s.token, "tok")
        self.assertEqual(s.profile, "7")
        self.assertEqual(s.username, "u")
        self.assertEqual(s.password, "p")
        self.assertEqual(s.epg_url, "http://epg")

    def test_type_autodetect(self):
        # Xtream بدون type → اكتشاف
        s = cl.source_from_dict({"name": "X", "server": "http://x", "username": "u", "password": "p"})
        self.assertIs(s.type, SourceType.XTREAM)
        # Stalker بدون type → اكتشاف من mac
        s = cl.source_from_dict({"name": "S", "portal": "http://x", "mac": "00:1A:79:AA:BB:CC"})
        self.assertIs(s.type, SourceType.STALKER)
        # M3U بدون type → اكتشاف من الامتداد
        s = cl.source_from_dict({"name": "M", "url": "http://x/list.m3u8"})
        self.assertIs(s.type, SourceType.M3U)

    def test_profile_object(self):
        s = cl.source_from_dict({"name": "P", "portal": "http://x", "mac": "00:1A:79:AA:BB:CC", "profile": {"id": 5, "name": "vip"}})
        self.assertEqual(s.profile, "5")


class TestTxtParsing(unittest.TestCase):
    def test_comments_and_blank(self):
        text = "\n# تعليق\n; another\n// third\n\n   \n"
        self.assertEqual(cl.parse_txt_sources(text), [])

    def test_bare_url_m3u(self):
        srcs = cl.parse_txt_sources("http://example.com/list.m3u8")
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.M3U)
        self.assertEqual(srcs[0].url, "http://example.com/list.m3u8")

    def test_bare_url_portal(self):
        srcs = cl.parse_txt_sources("http://portal.example/c")
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.STALKER)
        self.assertEqual(srcs[0].url, "http://portal.example/c")

    def test_pipe_simple(self):
        srcs = cl.parse_txt_sources("My Portal | http://portal.example/c")
        self.assertEqual(srcs[0].name, "My Portal")
        self.assertEqual(srcs[0].url, "http://portal.example/c")

    def test_pipe_full_order(self):
        line = "PortalX | stalker | http://portal.example/c | 00:1A:79:AA:BB:CC | TOKEN123 | profile1 | user | pass | http://epg"
        s = cl.parse_txt_sources(line)[0]
        self.assertEqual(s.name, "PortalX")
        self.assertIs(s.type, SourceType.STALKER)
        self.assertEqual(s.url, "http://portal.example/c")
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")
        self.assertEqual(s.token, "TOKEN123")
        self.assertEqual(s.profile, "profile1")
        self.assertEqual(s.username, "user")
        self.assertEqual(s.password, "pass")
        self.assertEqual(s.epg_url, "http://epg")

    def test_pipe_type_no_name(self):
        s = cl.parse_txt_sources("xtream | http://x | u | p")[0]
        # `u`,`p` بعد url → في ترتيب pipe الثابت: mac,token... لكن مع اكتشاف...
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.url, "http://x")

    def test_key_value_form(self):
        line = 'name=My Portal, type=stalker, portal=http://x, mac=00:1A:79:AA:BB:CC, token=ABC, profile=vip'
        s = cl.parse_txt_sources(line)[0]
        self.assertEqual(s.name, "My Portal")
        self.assertIs(s.type, SourceType.STALKER)
        self.assertEqual(s.url, "http://x")
        self.assertEqual(s.mac, "00:1A:79:AA:BB:CC")
        self.assertEqual(s.token, "ABC")
        self.assertEqual(s.profile, "vip")

    def test_key_value_xtream(self):
        line = "name=X server=http://x username=u password=p type=xtream"
        s = cl.parse_txt_sources(line)[0]
        self.assertIs(s.type, SourceType.XTREAM)
        self.assertEqual(s.username, "u")
        self.assertEqual(s.password, "p")

    def test_mixed_multiple_lines(self):
        text = (
            "# بواباتي\n"
            "PortalA | http://a | 00:1A:79:AA:BB:CC | T\n"
            "http://b/list.m3u\n"
            "name=C portal=http://c mac=001A79AABBCC\n"
        )
        srcs = cl.parse_txt_sources(text)
        self.assertEqual(len(srcs), 3)
        self.assertIs(srcs[1].type, SourceType.M3U)
        self.assertEqual(srcs[2].name, "C")

    def test_inline_comments(self):
        # تعليق مضمّن بعد مسافة لا يلوّث الرابط ولا الكشف عن النوع
        srcs = cl.parse_txt_sources(
            "http://x/c   # بوابة\n"
            "http://x/list.m3u8  # m3u\n"
            "name=K portal=http://x mac=00:1A:79:AA:BB:CC # comment\n"
        )
        self.assertEqual(srcs[0].url, "http://x/c")
        self.assertIs(srcs[1].type, SourceType.M3U)
        self.assertEqual(srcs[1].url, "http://x/list.m3u8")
        self.assertEqual(srcs[2].url, "http://x")
        self.assertEqual(srcs[2].name, "K")
        self.assertEqual(srcs[2].mac, "00:1A:79:AA:BB:CC")

    def test_m3u_content_txt_detected(self):
        # ملف TXT يحتوي فعلياً قائمة M3U → parse_txt_sources يرجع [] (يتعامل معه المستدعي)
        text = "#EXTM3U\n#EXTINF:-1,Ch\nhttp://x/y\n"
        self.assertEqual(cl.parse_txt_sources(text), [])
        self.assertTrue(cl.looks_like_m3u(text))


class TestFileLoading(unittest.TestCase):
    def test_load_json_file(self):
        srcs = cl.load_sources_from_json(os.path.join(FIXTURES, "sources.json"))
        self.assertGreaterEqual(len(srcs), 1)
        self.assertTrue(all(isinstance(s, Source) for s in srcs))

    def test_load_txt_file(self):
        srcs = cl.load_sources_from_txt(os.path.join(FIXTURES, "sources.txt"))
        self.assertGreaterEqual(len(srcs), 1)

    def test_load_sources_dispatch_json(self):
        srcs = cl.load_sources(os.path.join(FIXTURES, "sources.json"))
        self.assertTrue(srcs)

    def test_load_sources_dispatch_txt(self):
        srcs = cl.load_sources(os.path.join(FIXTURES, "sources.txt"))
        self.assertTrue(srcs)

    def test_load_sources_m3u_file(self):
        srcs = cl.load_sources(os.path.join(FIXTURES, "playlist.m3u"))
        self.assertEqual(len(srcs), 1)
        self.assertIs(srcs[0].type, SourceType.M3U)
        self.assertTrue(srcs[0].url.endswith("playlist.m3u"))

    def test_load_sources_m3u_content_txt(self):
        # ملف .txt يحتوي قائمة M3U
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "list.txt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n#EXTINF:-1,Ch\nhttp://x/y\n")
            srcs = cl.load_sources_from_txt(p)
            self.assertEqual(len(srcs), 1)
            self.assertIs(srcs[0].type, SourceType.M3U)

    def test_load_all_sources_directory(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.json"), "w", encoding="utf-8") as fh:
                json.dump([{"name": "J", "url": "http://j", "type": "m3u"}], fh)
            with open(os.path.join(d, "b.txt"), "w", encoding="utf-8") as fh:
                fh.write("name=T portal=http://t mac=00:1A:79:AA:BB:CC\n")
            with open(os.path.join(d, "c.m3u"), "w", encoding="utf-8") as fh:
                fh.write("#EXTM3U\n#EXTINF:-1,X\nhttp://x\n")
            srcs = cl.load_all_sources(d)
            self.assertEqual(len(srcs), 3)
            kinds = sorted(s.type.value for s in srcs)
            self.assertEqual(kinds, ["m3u", "m3u", "stalker"])

    def test_corrupt_json_skipped_in_dir(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "bad.json"), "w", encoding="utf-8") as fh:
                fh.write("{ not valid json ")
            with open(os.path.join(d, "good.json"), "w", encoding="utf-8") as fh:
                json.dump([{"name": "OK", "url": "http://ok", "type": "m3u"}], fh)
            srcs = cl.load_all_sources(d)
            self.assertEqual(len(srcs), 1)
            self.assertEqual(srcs[0].name, "OK")

    def test_bom_handling(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bom.txt")
            with open(p, "w", encoding="utf-8-sig") as fh:
                fh.write("name=B portal=http://b mac=00:1A:79:AA:BB:CC\n")
            srcs = cl.load_sources_from_txt(p)
            self.assertEqual(srcs[0].name, "B")


if __name__ == "__main__":
    unittest.main()
