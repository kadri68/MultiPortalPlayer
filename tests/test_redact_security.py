# -*- coding: utf-8 -*-
"""اختبارات أمان: تنقيح الأسرار، حدود HTTP، مصادقة صارمة، ترقيم Stalker، بناء IPK."""
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.player.resume import key_for_m3u, key_for_movie  # noqa: E402
from MultiPortalPlayer.player.stream_url import PlayerMode, StreamPlayback  # noqa: E402
from MultiPortalPlayer.providers import StalkerProvider, XtreamProvider  # noqa: E402
from MultiPortalPlayer.providers.errors import (  # noqa: E402
    AuthenticationError, ParseError, ProviderError,
)
from MultiPortalPlayer.providers.http_client import request  # noqa: E402
from MultiPortalPlayer.providers.xtream import _as_list  # noqa: E402
from MultiPortalPlayer.redact import (  # noqa: E402
    mask_secret, read_limited, redact_text, redact_url, safe_url_label,
)
from mock_server import MockHTTPServer  # noqa: E402

MAC = "00:1A:79:AA:BB:CC"
SECRET = "s3cr3t-value"


def xtream_provider(srv):
    src = Source(name="X", type=SourceType.XTREAM, url=srv.base_url,
                 username="user1", password=SECRET)
    return XtreamProvider(src, timeout=5, retries=0)


def stalker_provider(srv, **kw):
    src = Source(name="S", type=SourceType.STALKER, url=srv.base_url + "/c", mac=MAC)
    return StalkerProvider(src, timeout=5, retries=0, **kw)


class TestRedact(unittest.TestCase):
    def test_redact_url_xtream_path_and_query(self):
        url = "http://host:8080/live/user1/%s/101.ts?password=%s&x=1" % (SECRET, SECRET)
        out = redact_url(url)
        self.assertNotIn(SECRET, out)
        self.assertNotIn("user1", out)
        self.assertIn("/live/***/***/101.ts", out)
        self.assertIn("x=1", out)

    def test_redact_url_userinfo_and_token(self):
        out = redact_url("https://user1:%s@host/movie/u/p/9.mkv?token=%s" % (SECRET, SECRET))
        self.assertNotIn(SECRET, out)
        self.assertTrue(out.startswith("https://***@host/"))

    def test_redact_text_bearer_and_kv_and_embedded_url(self):
        text = ("failed http://h/player_api.php?username=u&password=%s "
                "Authorization: Bearer %s api_key=%s" % (SECRET, SECRET, SECRET))
        out = redact_text(text)
        self.assertNotIn(SECRET, out)
        self.assertIn("Authorization: ***", out)  # السر محذوف أياً كانت الصيغة

    def test_safe_url_label_host_only(self):
        self.assertEqual(
            safe_url_label("http://user1:%s@host:8080/live/u/p/1.ts?token=x" % SECRET),
            "http://host:8080")
        self.assertEqual(safe_url_label("not a url"), "")
        self.assertEqual(mask_secret(SECRET), "***")
        self.assertEqual(mask_secret(""), "")

    def test_provider_error_redacts_at_storage_and_str(self):
        err = ProviderError(
            "boom password=%s" % SECRET, provider="xtream",
            url="http://h/live/user1/%s/1.ts" % SECRET)
        self.assertNotIn(SECRET, err.message)
        self.assertNotIn(SECRET, err.url)
        self.assertNotIn(SECRET, str(err))
        self.assertNotIn("user1", str(err))
        # حتى لو عُدّلت الحقول بعد الإنشاء، __str__ ينقّح ثانية
        err.message = "later token=%s" % SECRET
        err.url = "http://h/x?token=%s" % SECRET
        self.assertNotIn(SECRET, str(err))


class TestHttpSafety(unittest.TestCase):
    def test_rejects_non_http_schemes(self):
        for url in ("file:///etc/passwd", "ftp://host/x", "host/no-scheme",
                    "http:///no-host"):
            with self.assertRaises(ProviderError, msg=url):
                request(url, timeout=1, retries=0)

    def test_size_limit_via_content_length(self):
        body = json.dumps({"data": "x" * 500}).encode()
        with MockHTTPServer(lambda req, raw: (200, body, {})) as srv:
            with self.assertRaises(ProviderError):
                request(srv.base_url + "/big?password=" + SECRET,
                        timeout=5, retries=0, max_bytes=64)

    def test_read_limited_chunked_without_length(self):
        class Resp:
            headers = {}

            def __init__(self):
                self._buf = io.BytesIO(b"x" * 1000)

            def read(self, n=-1):
                return self._buf.read(n)

        with self.assertRaises(ValueError):
            read_limited(Resp(), 100)
        self.assertEqual(len(read_limited(Resp(), 2000)), 1000)


class TestXtreamStrictAuth(unittest.TestCase):
    def _auth_result(self, body):
        with MockHTTPServer(
                lambda req, raw: (200, json.dumps(body).encode(), {})) as srv:
            return xtream_provider(srv).authenticate()

    def test_accepts_auth_1_and_string_1(self):
        for auth in (1, "1"):
            body = {"user_info": {"auth": auth, "status": "Active"},
                    "server_info": {}}
            self.assertTrue(self._auth_result(body))

    def test_rejects_false_auth_variants(self):
        variants = [
            {},                                            # لا user_info
            {"user_info": "yes"},                          # ليست قاموساً
            {"user_info": {"status": "Active"}},           # auth مفقود
            {"user_info": {"auth": 0, "status": "Active"}},
            {"user_info": {"auth": "0", "status": "Active"}},
            {"user_info": {"auth": 2, "status": "Active"}},
            {"user_info": {"auth": True, "status": "Active"}},
            {"user_info": {"auth": 1, "status": "Expired"}},
            {"user_info": {"auth": "1", "status": "disabled"}},
            {"user_info": {"auth": 1, "status": "BANNED"}},
        ]
        for body in variants:
            with self.assertRaises(AuthenticationError, msg=repr(body)):
                self._auth_result(body)

    def test_as_list_no_phantom_from_error_dict(self):
        self.assertEqual(_as_list({"error": "invalid credentials"}), [])
        self.assertEqual(_as_list({"user_info": {"auth": 0}}), [])
        self.assertEqual(_as_list({"message": "nope"}), [])
        self.assertEqual(len(_as_list({"category_id": "1", "category_name": "N"})), 1)
        self.assertEqual(len(_as_list([{"id": 1}, "junk", {"id": 2}])), 2)

    def test_live_streams_error_dict_is_empty(self):
        body = {"error": "auth failed"}
        with MockHTTPServer(
                lambda req, raw: (200, json.dumps(body).encode(), {})) as srv:
            self.assertEqual(xtream_provider(srv).live_streams(), [])

    def test_container_extension_sanitized(self):
        def responder(req, raw):
            body = [{"stream_id": 5, "name": "F",
                     "container_extension": "../../etc/passwd"}]
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            p = xtream_provider(srv)
            item = p.vod_streams()[0]
            self.assertEqual(item.container_extension, "mp4")
            self.assertTrue(item.stream_url.endswith("/5.mp4"))
            self.assertTrue(p.vod_url("9", ext="mkv;rm -rf").endswith("/9.mp4"))
            self.assertTrue(p.vod_url("9", ext="mkv").endswith("/9.mkv"))

    def test_info_not_dict_raises_parse_error(self):
        def responder(req, raw):
            action = req["query"].get("action")
            if action == "get_vod_info":
                body = {"info": "oops", "movie_data": {"stream_id": 5}}
            else:
                body = {"info": ["oops"], "episodes": {}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            p = xtream_provider(srv)
            with self.assertRaises(ParseError):
                p.vod_info("5")
            with self.assertRaises(ParseError):
                p.series_info("7")


class TestStalkerStrict(unittest.TestCase):
    def test_missing_or_invalid_mac_raises(self):
        for mac in (None, "", "not-a-mac", "00:00:00:00:00:00", "ZZ:1A:79:AA:BB:CC"):
            src = Source(name="S", type=SourceType.STALKER,
                         url="http://host/c", mac=mac)
            with self.assertRaises(AuthenticationError, msg=repr(mac)):
                StalkerProvider(src)

    def test_handshake_requires_token(self):
        for body in ({"js": {}}, {"js": {"token": ""}}, {"js": []},
                     {"js": {"error": "bad mac"}}):
            with MockHTTPServer(
                    lambda req, raw, b=body: (200, json.dumps(b).encode(), {})) as srv:
                with self.assertRaises(AuthenticationError, msg=repr(body)):
                    stalker_provider(srv).handshake()

    def test_js_error_after_one_reauth_raises(self):
        counts = {"handshake": 0, "genres": 0}

        def responder(req, raw):
            q = req["query"]
            if q.get("action") == "handshake":
                counts["handshake"] += 1
                body = {"js": {"token": "TOK"}}
            else:
                counts["genres"] += 1
                body = {"js": {"error": "authorization failed token=" + SECRET}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            with self.assertRaises(AuthenticationError) as ctx:
                stalker_provider(srv).live_categories()
            self.assertNotIn(SECRET, str(ctx.exception))
        self.assertEqual(counts["handshake"], 1)   # إعادة مصادقة واحدة فقط
        self.assertEqual(counts["genres"], 2)      # محاولة + إعادة

    def test_cookie_sanitized_and_base_headers_cannot_override(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://host/c", mac=MAC)
        p = StalkerProvider(
            src, language="en; evil=1", timezone="Europe/London\r\nX-Injected: 1",
            headers={"authorization": "Bearer EVIL", "Cookie": "mac=EVIL",
                     "X-Custom": "kept"})
        p.token = "REALTOK"
        headers = p._headers()
        self.assertNotIn("evil", headers["Cookie"])
        self.assertNotIn("X-Injected", headers["Cookie"])
        self.assertNotIn("\r", headers["Cookie"])
        self.assertIn("mac=" + MAC, headers["Cookie"])
        self.assertIn("stb_lang=en", headers["Cookie"])
        self.assertEqual(headers["Authorization"], "Bearer REALTOK")
        self.assertNotIn("authorization", headers)
        self.assertEqual(headers["X-Custom"], "kept")

    def test_portal_info_masks_token_and_profile_secrets(self):
        def responder(req, raw):
            if req["query"].get("action") == "handshake":
                body = {"js": {"token": "TOK123"}}
            else:
                body = {"js": {"name": "MAG", "token": "TOK123",
                               "password": SECRET}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            info = stalker_provider(srv).portal_info()
            self.assertEqual(info["token"], "***")
            self.assertEqual(info["profile"]["token"], "***")
            self.assertEqual(info["profile"]["password"], "***")
            self.assertNotIn("TOK123", json.dumps(info))
            self.assertNotIn(SECRET, json.dumps(info))

    def test_relative_logo_joined_to_portal_root(self):
        def responder(req, raw):
            body = {"js": {"total_items": 2, "max_page_items": 14, "data": [
                {"id": "1", "name": "A", "cmd": "http://s/1", "logo": "/logos/a.png"},
                {"id": "2", "name": "B", "cmd": "http://s/2", "logo": "logos/b.png"},
            ]}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            src = Source(name="S", type=SourceType.STALKER,
                         url=srv.base_url + "/stalker_portal/c", mac=MAC)
            items = StalkerProvider(src, timeout=5, retries=0).live_streams()
            self.assertEqual(items[0].logo, srv.base_url + "/logos/a.png")
            self.assertEqual(items[1].logo,
                             srv.base_url + "/stalker_portal/logos/b.png")


def paged_responder(total=5, per_page=2):
    def responder(req, raw):
        q = req["query"]
        page = int(q.get("p") or 1)
        start = (page - 1) * per_page
        data = [{"id": str(i), "name": "Item %d" % i, "cmd": "http://s/%d" % i}
                for i in range(start, min(start + per_page, total))]
        body = {"js": {"total_items": total, "max_page_items": per_page,
                       "data": data}}
        return 200, json.dumps(body).encode(), {}

    return responder


class TestStalkerPagination(unittest.TestCase):
    def test_default_fetches_all_pages_live_vod_series(self):
        with MockHTTPServer(paged_responder()) as srv:
            p = stalker_provider(srv)
            self.assertEqual([i.id for i in p.live_streams()],
                             ["0", "1", "2", "3", "4"])
            self.assertEqual(len(p.vod_streams()), 5)
            self.assertEqual(len(p.series()), 5)

    def test_explicit_page_fetches_only_that_page(self):
        with MockHTTPServer(paged_responder()) as srv:
            p = stalker_provider(srv)
            self.assertEqual([i.id for i in p.live_streams(page=2)], ["2", "3"])
            self.assertEqual([i.id for i in p.vod_streams(page=3)], ["4"])

    def test_page_cap(self):
        with MockHTTPServer(paged_responder(total=1000, per_page=1)) as srv:
            p = stalker_provider(srv)
            p.max_pages = 3
            self.assertEqual(len(p.live_streams()), 3)

    def test_duplicate_page_stops(self):
        def responder(req, raw):  # بوابة تتجاهل p وتعيد الصفحة نفسها بلا total
            body = {"js": {"data": [{"id": "1", "name": "A", "cmd": "http://s/1"},
                                    {"id": "2", "name": "B", "cmd": "http://s/2"}]}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            items = stalker_provider(srv).live_streams()
            self.assertEqual([i.id for i in items], ["1", "2"])

    def test_episode_cmd_kept_and_resolved_via_create_link(self):
        seen = {}

        def responder(req, raw):
            q = req["query"]
            if q.get("action") == "create_link":
                seen["type"] = q.get("type")
                seen["cmd"] = q.get("cmd")
                body = {"js": {"cmd": "http://stream/final/e1.ts"}}
            else:
                body = {"js": {"name": "Show", "seasons": [
                    {"season": 1, "episodes": [
                        {"id": "e1", "number": 1, "name": "Pilot",
                         "cmd": "ffmpeg http://raw/e1"}]}]}}
            return 200, json.dumps(body).encode(), {}

        with MockHTTPServer(responder) as srv:
            p = stalker_provider(srv)
            ep = p.series_info("77").seasons[0].episodes[0]
            self.assertEqual(ep.cmd, "ffmpeg http://raw/e1")
            self.assertEqual(p.resolve_stream_url(ep),
                             "http://stream/final/e1.ts")
            self.assertEqual(seen["cmd"], "ffmpeg http://raw/e1")
            self.assertEqual(seen["type"], "vod")


class TestStreamPlaybackSafety(unittest.TestCase):
    def test_service_type_follows_mode_on_direct_construction(self):
        self.assertEqual(
            StreamPlayback(url="http://s/1", mode=PlayerMode.EXTEPLAYER3).service_type,
            5002)
        self.assertEqual(
            StreamPlayback(url="http://s/1", mode="gstplayer").service_type, 5001)
        self.assertEqual(
            StreamPlayback(url="http://s/1", mode="system").service_type, 4097)
        # صريح يبقى كما هو
        self.assertEqual(
            StreamPlayback(url="http://s/1", mode="exteplayer3",
                           service_type=4097).service_type, 4097)

    def test_to_dict_redacts_url_headers_and_references(self):
        pb = StreamPlayback(
            url="http://h/live/user1/%s/1.ts?token=%s" % (SECRET, SECRET),
            name="Ch", mode="exteplayer3",
            headers={"Authorization": "Bearer " + SECRET,
                     "Cookie": "mac=" + SECRET, "User-Agent": "UA"})
        d = pb.to_dict()
        blob = json.dumps(d)
        self.assertNotIn(SECRET, blob)
        self.assertNotIn("user1", d["url"])
        self.assertEqual(d["headers"]["Authorization"], "***")
        self.assertEqual(d["headers"]["Cookie"], "***")
        self.assertEqual(d["headers"]["User-Agent"], "UA")
        # الكائن نفسه ما زال صالحاً للتشغيل
        self.assertIn(SECRET, pb.url)


class TestResumeKeys(unittest.TestCase):
    def test_secret_url_identity_is_hashed(self):
        url = "http://h/live/user1/%s/1.ts" % SECRET
        key = key_for_movie("s", url=url)
        self.assertNotIn(SECRET, key)
        self.assertNotIn("user1", key)
        self.assertEqual(key, key_for_movie("s", url=url))  # ثابت
        m3u_key = key_for_m3u("s", url="http://h/list.m3u?token=" + SECRET)
        self.assertNotIn(SECRET, m3u_key)

    def test_plain_url_identity_unchanged(self):
        self.assertTrue(key_for_movie("s", url="http://x").endswith("http://x"))


class TestBuildIpk(unittest.TestCase):
    ROOT_FILES = ["__init__.py", "plugin.py", "redact.py", "app_settings.py", "i18n.py", "account_tools.py", "list_cache.py", "local_edits.py", "models.py",
                  "config_loader.py", "m3u_parser.py", "storage.py",
                  "search.py", "developer.py", "m3u_auto.py"]

    def _make_tree(self, base):
        src = os.path.join(base, "src")
        control = os.path.join(base, "CONTROL")
        for sub in ("providers", "player", "ui", "skin_fhd"):
            os.makedirs(os.path.join(src, sub))
            with open(os.path.join(src, sub, "__init__.py"), "w") as fh:
                fh.write("# ok\n")
        for name in self.ROOT_FILES:
            with open(os.path.join(src, name), "w") as fh:
                fh.write("# ok\n")
        with open(os.path.join(src, "plugin.png"), "wb") as fh:
            fh.write(b"\x89PNG")
        with open(os.path.join(src, "skin_fhd", "skin.xml"), "w") as fh:
            fh.write("<skin/>\n")
        # ملفات شاردة يجب ألا تُشحن من المجلدات الفرعية
        for rel in ("providers/secret.txt", "player/debug.log",
                    "ui/notes.md", "skin_fhd/extra.json"):
            with open(os.path.join(src, rel), "w") as fh:
                fh.write("stray\n")
        os.makedirs(control)
        with open(os.path.join(control, "control"), "w") as fh:
            fh.write("Package: Old\nVersion: 0.1\nArchitecture: all\n"
                     "Maintainer: Old Person\nDepends: olddep\n"
                     "Description: old description\n old continuation\n")
        return src, control

    def _run_build(self, base, src, control, extra_env=None):
        env = dict(os.environ)
        env.update({"SRC_DIR": src, "CONTROL_DIR": control,
                    "BUILD_DIR": os.path.join(base, "build"),
                    "OUTPUT_DIR": os.path.join(base, "dist"),
                    "VERSION": "9.9"})
        env.update(extra_env or {})
        return subprocess.run(
            ["sh", os.path.join(PROJECT_ROOT, "build_ipk.sh")],
            env=env, capture_output=True, text=True, timeout=60)

    def test_build_selective_copy_and_control_overrides(self):
        with tempfile.TemporaryDirectory() as base:
            src, control = self._make_tree(base)
            result = self._run_build(base, src, control, {
                "MAINTAINER": "Test Person <t@example.com>",
                "DESCRIPTION": "New description",
                "DEPENDS": "python3, some-dep",
            })
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            tmp = os.path.join(base, "build", "tmp")
            with tarfile.open(os.path.join(tmp, "data.tar.gz")) as tar:
                names = tar.getnames()
            self.assertTrue(any(n.endswith("/redact.py") for n in names), names)
            for stray in ("secret.txt", "debug.log", "notes.md", "extra.json"):
                self.assertFalse(any(stray in n for n in names), names)
            self.assertFalse(any(n.endswith((".pyc", ".pyo")) for n in names))
            with tarfile.open(os.path.join(tmp, "control.tar.gz")) as tar:
                member = [m for m in tar.getmembers()
                          if m.name.endswith("control")][0]
                text = tar.extractfile(member).read().decode()
            self.assertIn("Maintainer: Test Person <t@example.com>", text)
            self.assertIn("Description: New description", text)
            self.assertNotIn("old continuation", text)
            self.assertIn("Depends: python3, some-dep", text)
            self.assertIn("Version: 9.9", text)

    def test_build_fails_on_missing_required_file(self):
        with tempfile.TemporaryDirectory() as base:
            src, control = self._make_tree(base)
            os.remove(os.path.join(src, "redact.py"))
            result = self._run_build(base, src, control)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("redact.py", result.stderr)

    def test_build_fails_on_syntax_error(self):
        with tempfile.TemporaryDirectory() as base:
            src, control = self._make_tree(base)
            with open(os.path.join(src, "providers", "broken.py"), "w") as fh:
                fh.write("def broken(:\n")
            result = self._run_build(base, src, control)
            self.assertNotEqual(result.returncode, 0)

    def test_build_fails_on_explicit_missing_src_dir(self):
        with tempfile.TemporaryDirectory() as base:
            src, control = self._make_tree(base)
            result = self._run_build(base, os.path.join(base, "nope"), control)
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
