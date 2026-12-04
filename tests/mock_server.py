# -*- coding: utf-8 -*-
"""خادم HTTP وهمي للاختبارات (http.server في خيط منفصل)."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable, Dict, Tuple


class MockHTTPServer:
    def __init__(self, responder: Callable[[Dict, str], Tuple[int, bytes, Dict[str, str]]]):
        self.responder = responder
        self.requests = []  # يحفظ (path, query_dict) للفحص
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer._handle(self)

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                outer._handle(self)

            def log_message(self, *args):  # إسكات السجل
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.handle_error = lambda *a, **k: None  # глушим шум BrokenPipe на стороне сервера
        self.port = self.httpd.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % self.port
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def _handle(self, handler):
        from urllib.parse import urlparse, parse_qs
        parsed = urlparse(handler.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self.requests.append((parsed.path, query, dict(handler.headers)))
        try:
            status, body, headers = self.responder({"path": parsed.path, "query": query}, handler.path)
        except Exception as exc:  # noqa: BLE001
            status, body, headers = 500, ("server error: %s" % exc).encode(), {}
        handler.send_response(status)
        for k, v in (headers or {}).items():
            handler.send_header(k, v)
        if "Content-Type" not in (headers or {}):
            handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        try:
            handler.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=2)
        return False
