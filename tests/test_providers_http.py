# -*- coding: utf-8 -*-
"""اختبارات طبقة HTTP + الأخطاء + الخيوط + create_provider."""
import os
import sys
import time
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PROJECT_ROOT))
sys.path.insert(0, PROJECT_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MultiPortalPlayer.models import Source, SourceType  # noqa: E402
from MultiPortalPlayer.providers import create_provider, StalkerProvider, XtreamProvider  # noqa: E402
from MultiPortalPlayer.providers.errors import (  # noqa: E402
    AuthenticationError, NetworkError, NotFoundError, ProviderError, ProviderTimeoutError,
)
from MultiPortalPlayer.providers.http_client import get_json, request, run_async  # noqa: E402
from mock_server import MockHTTPServer  # noqa: E402


class TestHttpClient(unittest.TestCase):
    def test_get_json_ok(self):
        def responder(req, raw):
            return 200, b'{"hello": "world"}', {}
        with MockHTTPServer(responder) as srv:
            self.assertEqual(get_json(srv.base_url + "/x", timeout=5, retries=0), {"hello": "world"})

    def test_timeout(self):
        def responder(req, raw):
            time.sleep(1.0)
            return 200, b'{}', {}
        with MockHTTPServer(responder) as srv:
            with self.assertRaises(ProviderTimeoutError):
                request(srv.base_url + "/slow", timeout=0.1, retries=0)

    def test_retry_then_success(self):
        state = {"n": 0}
        def responder(req, raw):
            state["n"] += 1
            if state["n"] == 1:
                return 500, b'err', {}
            return 200, b'{"ok": true}', {}
        with MockHTTPServer(responder) as srv:
            data = get_json(srv.base_url + "/r", timeout=5, retries=2, backoff=0.01)
            self.assertEqual(data, {"ok": True})
            self.assertEqual(state["n"], 2)

    def test_http_401(self):
        with MockHTTPServer(lambda req, raw: (401, b'no', {})) as srv:
            with self.assertRaises(AuthenticationError):
                request(srv.base_url + "/x", timeout=5, retries=0)

    def test_http_403(self):
        with MockHTTPServer(lambda req, raw: (403, b'no', {})) as srv:
            with self.assertRaises(AuthenticationError):
                request(srv.base_url + "/x", timeout=5, retries=0)

    def test_http_404(self):
        with MockHTTPServer(lambda req, raw: (404, b'no', {})) as srv:
            with self.assertRaises(NotFoundError):
                request(srv.base_url + "/x", timeout=5, retries=0)

    def test_http_500(self):
        with MockHTTPServer(lambda req, raw: (500, b'no', {})) as srv:
            with self.assertRaises(ProviderError):
                request(srv.base_url + "/x", timeout=5, retries=0)

    def test_network_error_unreachable(self):
        with self.assertRaises(NetworkError):
            request("http://127.0.0.1:1/nope", timeout=1, retries=0)

    def test_invalid_json_raises_parse(self):
        with MockHTTPServer(lambda req, raw: (200, b'not json', {})) as srv:
            with self.assertRaises(ProviderError):
                get_json(srv.base_url + "/x", timeout=5, retries=0)

    def test_run_async_future_and_callbacks(self):
        def slow(x):
            time.sleep(0.05)
            return x * 2
        got = {}
        fut = run_async(slow, 21, callback=lambda r: got.setdefault("cb", r))
        self.assertEqual(fut.result(timeout=3), 42)
        time.sleep(0.05)
        self.assertEqual(got.get("cb"), 42)

    def test_run_async_errback(self):
        def boom():
            raise ValueError("x")
        err = {}
        fut = run_async(boom, errback=lambda e: err.setdefault("e", e))
        with self.assertRaises(ValueError):
            fut.result(timeout=3)
        time.sleep(0.05)
        self.assertIn("e", err)


class TestCreateProvider(unittest.TestCase):
    def test_xtream(self):
        src = Source(name="X", type=SourceType.XTREAM, url="http://x", username="u", password="p")
        self.assertIsInstance(create_provider(src), XtreamProvider)

    def test_stalker(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://x/c", mac="00:1A:79:AA:BB:CC")
        self.assertIsInstance(create_provider(src), StalkerProvider)

    def test_unknown_raises(self):
        src = Source(name="M", type=SourceType.M3U, url="http://x.m3u")
        with self.assertRaises(ProviderError):
            create_provider(src)

    def test_provider_run_async_method(self):
        src = Source(name="S", type=SourceType.STALKER, url="http://x/c", mac="00:1A:79:AA:BB:CC")
        p = StalkerProvider(src)
        fut = p.run_async(lambda: 7)
        self.assertEqual(fut.result(timeout=3), 7)


if __name__ == "__main__":
    unittest.main()
