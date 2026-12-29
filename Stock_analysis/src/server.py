"""Optional local dashboard with an on-demand analysis endpoint."""

import json
import logging
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from .main import HTML, LATEST, analyse, render, write


class DashboardHandler(BaseHTTPRequestHandler):
    def reply(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != self.server.host:
            self.send_error(404)
            return
        html = HTML.read_bytes().replace(
            b'<html lang="en">', b'<html lang="en" data-local="true">', 1
        )
        self.reply(200, "text/html; charset=utf-8", html)

    def do_POST(self):
        # Only the same-origin dashboard may start a run. No CORS or file routes.
        if (
            self.path != "/refresh"
            or self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("X-MyStockBro") != "refresh"
        ):
            self.send_error(403)
            return
        if not self.server.refresh_lock.acquire(blocking=False):
            self.send_error(409)
            return
        try:
            analyse(refresh_quotes=True)
            payload = LATEST.read_bytes()
        except Exception:
            logging.getLogger(__name__).exception("Local refresh failed")
            self.send_error(502)
            return
        finally:
            self.server.refresh_lock.release()
        self.reply(200, "application/json", payload)


def serve(open_browser=True):
    if not LATEST.exists():
        analyse()
    else:
        write(HTML, render(json.loads(LATEST.read_text())))
    with ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler) as server:
        server.host = "127.0.0.1:" + str(server.server_port)
        server.refresh_lock = Lock()
        url = "http://" + server.host + "/"
        print(f"Dashboard at {url} (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
