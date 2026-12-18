"""Private, per-launch browser session. No filesystem routes, wildcards or proxying."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from paperchoose.core import ReviewError, _bad_float, _objects, require

from .workbench import Session

MAX_BODY = 34 * 1024 * 1024
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
)
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}


class Internal(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True
    allow_reuse_address = False

    def __init__(self, session):
        self.token = secrets.token_urlsafe(32)
        self.session = session
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.seen = time.monotonic()
        super().__init__(("127.0.0.1", 0), Page)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.url = self.origin + "/#" + self.token
        self.timeout = 0.6

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(24)
        return connection, address

    def handle_error(self, request, client_address):
        # Never print file contents, local paths or session identifiers.
        if sys.stderr:
            print("本机页面连接已中断。", file=sys.stderr)


class Page(BaseHTTPRequestHandler):
    server_version = "PaperChoose"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(
                body, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        self.send_response(status)
        for name, value in [
            ("Content-Type", kind),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            ("X-Frame-Options", "DENY"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
        ]:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        return self.headers.get_all("Host") == [self.server.origin[7:]]

    def do_GET(self):
        if not self.local_host() or self.path not in ASSETS:
            return self.reply(404, {"error": "页面不可用。"})
        file, kind = ASSETS[self.path]
        self.reply(200, Path(__file__).with_name(file).read_bytes(), kind)

    def do_POST(self):
        server = self.server
        if not (
            self.local_host()
            and self.headers.get_all("Origin") == [server.origin]
            and secrets.compare_digest(
                self.headers.get("X-Paper-Session", "").encode(), server.token.encode()
            )
        ):
            return self.reply(403, {"error": "这次连接已失效，请重新打开 Paper Choose。"})
        if self.headers.get_content_type() != "application/json" or self.headers.get(
            "Transfer-Encoding"
        ):
            return self.reply(415, {"error": "请求格式有误。"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            require(0 <= length <= MAX_BODY, "文件过大，请按章节配对。")
            raw = self.rfile.read(length)
            require(len(raw) == length, "文件未读完，请重新导入。")
            data = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_objects, parse_constant=_bad_float
            )
            require(isinstance(data, dict), "缺少操作信息。")
            server.seen = time.monotonic()
            if self.path == "/ping":
                return self.reply(200, {"ok": True})
            if not server.lock.acquire(blocking=False):
                return self.reply(409, {"error": "上一项操作还在进行，请稍后重试。"})
            try:
                if self.path == "/resume":
                    out = (
                        {**server.session.view(), "imports": server.session.imports}
                        if server.session.active
                        else {}
                    )
                elif self.path == "/quit":
                    out = server.session.reset()
                    server.stopping.set()
                else:
                    out = server.session.handle(self.path[1:], data)
            finally:
                server.seen = time.monotonic()
                server.lock.release()
            return self.reply(200, out)
        except ReviewError as e:
            return self.reply(422, {"error": str(e)[:450]})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
            return self.reply(400, {"error": "无法使用这份文件，请检查文件格式和配对。"})
        except OSError:
            return self.reply(500, {"error": "无法读取本机任务，请检查可用空间或文件是否完整。"})
        except Exception:  # noqa: BLE001 - the HTTP boundary must not disclose private diagnostics
            return self.reply(500, {"error": "本次检查未完成。原稿没有更改，请重新导入。"})


def main():
    cli = argparse.ArgumentParser(description="Paper Choose 本机工作台")
    cli.add_argument("--no-browser", action="store_true", help="将本次本机地址写到控制台")
    cli.add_argument("--session-file", type=Path, help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.session_file and not args.no_browser:
        cli.error("--session-file 仅用于独立检查")
    with tempfile.TemporaryDirectory(prefix="PaperChoose-") as p, Internal(Session(p)) as srv:
        if args.no_browser:
            if args.session_file:
                with args.session_file.open("x", encoding="utf-8") as f:
                    f.write(srv.url)
            elif sys.stdout:
                print(srv.url, flush=True)
        elif not webbrowser.open(srv.url, new=2):
            if os.name == "nt":
                os.startfile(srv.url)
            elif sys.stdout:
                print(srv.url, flush=True)
        while not srv.stopping.is_set() and (
            srv.lock.locked() or time.monotonic() - srv.seen < 1200
        ):
            srv.handle_request()
