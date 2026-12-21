"""
Local web UI server for the extractor (served on 127.0.0.1 only).

Every API call needs a per-run secret embedded in the page, and requests with
a foreign Host header are refused, so other websites you visit cannot drive
it or read your data.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import browser_auth
from .api import YWHClient, YWHError, build_output, extract_programs

UI_FILE = Path(__file__).parent / "ui" / "index.html"
MAX_BODY = 256 * 1024


class State:
    def __init__(self, output: str, delay: float):
        self.lock = threading.Lock()
        self.output = output
        self.delay = delay
        self.client: YWHClient | None = None
        self.user: dict | None = None
        self.totp_token: str | None = None
        self.browser_nonce: str | None = None
        self.browser_error: str | None = None
        self.results: list[dict] = []
        self.job = self._new_job()

    @staticmethod
    def _new_job() -> dict:
        return {"running": False, "done": 0, "total": 0, "current": None, "log": [],
                "error": None, "finished_at": None, "saved_to": None, "stop": False}

    def log(self, msg: str) -> None:
        with self.lock:
            self.job["log"].append(msg)
            self.job["log"] = self.job["log"][-300:]

    def public(self) -> dict:
        with self.lock:
            job = {k: v for k, v in self.job.items() if k != "stop"}
            return {
                "authenticated": self.user is not None,
                "user": {"username": (self.user or {}).get("username")} if self.user else None,
                "needs_totp": self.totp_token is not None,
                "browser_waiting": self.browser_nonce is not None,
                "browser_error": self.browser_error,
                "result_count": len(self.results),
                "job": job,
            }


class Handler(BaseHTTPRequestHandler):
    server: "UIServer"

    def log_message(self, *args):
        pass

    @property
    def st(self) -> State:
        return self.server.state

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _error(self, msg: str, code: int = 400):
        self._json({"error": msg}, code)

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _key_ok(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-UI-Key", ""), self.server.key)

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length > MAX_BODY:
            raise ValueError("Request too large.")
        return self.rfile.read(length)

    def _json_body(self) -> dict:
        raw = self._body()
        return json.loads(raw) if raw else {}

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"Forbidden host", "text/plain")
        path = urlparse(self.path).path
        if path == "/":
            html = UI_FILE.read_text(encoding="utf-8").replace("__UI_KEY__", self.server.key)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if path == "/receive":
            return self._send(200, browser_auth.receiver_page("/submit").encode(), "text/html; charset=utf-8")
        if not path.startswith("/api/"):
            return self._send(404, b"Not found", "text/plain")
        if not self._key_ok():
            return self._error("Missing or bad UI key.", 403)
        if path == "/api/state":
            return self._json(self.st.public())
        if path == "/api/results":
            with self.st.lock:
                return self._json(build_output(self.st.results))
        return self._error("Not found", 404)

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, b"Forbidden host", "text/plain")
        path = urlparse(self.path).path
        try:
            if path == "/submit":  # protected by the snippet nonce, not the UI key
                return self._browser_submit()
            if not path.startswith("/api/") or not self._key_ok():
                return self._error("Missing or bad UI key.", 403)
            body = self._json_body()
            route = {
                "/api/login": self._login,
                "/api/totp": self._totp,
                "/api/token": self._token,
                "/api/browser/start": self._browser_start,
                "/api/logout": self._logout,
                "/api/extract": self._extract,
                "/api/stop": self._stop,
            }.get(path)
            if not route:
                return self._error("Not found", 404)
            return route(body)
        except (ValueError, json.JSONDecodeError) as exc:
            return self._error(str(exc))
        except YWHError as exc:
            return self._error(str(exc), 401)

    def _new_client(self) -> YWHClient:
        return YWHClient(delay=self.st.delay)

    def _set_authenticated(self, client: YWHClient, user: dict | None = None):
        if user is None:
            user = client.use_token([client.session.headers["Authorization"].split(" ", 1)[1]])
        with self.st.lock:
            self.st.client, self.st.user = client, user
            self.st.totp_token = self.st.browser_nonce = self.st.browser_error = None

    def _login(self, body: dict):
        email, password = body.get("email"), body.get("password")
        if not email or not password:
            raise ValueError("Email and password are required.")
        client = self._new_client()
        totp_token = client.login_start(email, password)
        if totp_token:
            with self.st.lock:
                self.st.client, self.st.totp_token = client, totp_token
            return self._json({"needs_totp": True})
        self._set_authenticated(client)
        return self._json({"ok": True})

    def _totp(self, body: dict):
        with self.st.lock:
            client, totp_token = self.st.client, self.st.totp_token
        if not client or not totp_token:
            raise ValueError("No login in progress.")
        client.login_totp(totp_token, str(body.get("code", "")))
        self._set_authenticated(client)
        return self._json({"ok": True})

    def _token(self, body: dict):
        token = (body.get("token") or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        if not token:
            raise ValueError("Token is required.")
        client = self._new_client()
        self._set_authenticated(client, client.use_token([token]))
        return self._json({"ok": True})

    def _browser_start(self, _body: dict):
        nonce = secrets.token_urlsafe(24)
        with self.st.lock:
            self.st.browser_nonce, self.st.browser_error = nonce, None
        port = self.server.server_address[1]
        return self._json({"snippet": browser_auth.build_snippet(f"http://127.0.0.1:{port}/receive", nonce)})

    def _browser_submit(self):
        with self.st.lock:
            nonce = self.st.browser_nonce
        if not nonce:
            return self._send(400, b"Not waiting for a browser token. Click 'Generate snippet' in the UI first.",
                              "text/plain; charset=utf-8")
        try:
            tokens = browser_auth.decode_payload(self._body().decode(errors="replace"), nonce)
            client = self._new_client()
            self._set_authenticated(client, client.use_token(tokens))
        except (ValueError, YWHError) as exc:
            with self.st.lock:
                self.st.browser_error = str(exc)
            return self._send(400, f"Failed: {exc}".encode(), "text/plain; charset=utf-8")
        return self._send(200, "Logged in. You can close this tab and go back to the extractor UI.".encode(),
                          "text/plain; charset=utf-8")

    def _logout(self, _body: dict):
        with self.st.lock:
            self.st.client = self.st.user = self.st.totp_token = self.st.browser_nonce = None
            self.st.job["stop"] = True
        return self._json({"ok": True})

    def _extract(self, body: dict):
        st = self.st
        with st.lock:
            if not st.client or not st.user:
                return self._error("Not logged in.", 401)
            if st.job["running"]:
                return self._error("An extraction is already running.", 409)
            st.job = State._new_job()
            st.job["running"] = True
            client = st.client
        slugs = [s.strip() for s in body.get("slugs", []) if isinstance(s, str) and s.strip()] or None
        list_only = bool(body.get("list_only"))
        threading.Thread(target=self._run_job, args=(client, slugs, list_only), daemon=True).start()
        return self._json({"ok": True})

    def _run_job(self, client: YWHClient, slugs, list_only: bool):
        st = self.st

        def progress(done, total, slug):
            with st.lock:
                st.job.update(done=done, total=total, current=slug)

        try:
            results = extract_programs(
                client, slugs, list_only=list_only, include_raw=True, log=st.log,
                on_progress=progress, should_stop=lambda: st.job["stop"],
            )
            with open(st.output, "w", encoding="utf-8") as fh:
                json.dump(build_output(results), fh, indent=2, ensure_ascii=False)
            st.log(f"[+] {len(results)} programs saved to {st.output}")
            with st.lock:
                st.results = results
                st.job["saved_to"] = os.path.abspath(st.output)
        except Exception as exc:
            st.log(f"[-] {exc}")
            with st.lock:
                st.job["error"] = str(exc)
        finally:
            with st.lock:
                st.job["running"] = False
                st.job["finished_at"] = datetime.now(timezone.utc).isoformat()

    def _stop(self, _body: dict):
        with self.st.lock:
            self.st.job["stop"] = True
        return self._json({"ok": True})


class UIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, state: State):
        super().__init__(("127.0.0.1", port), Handler)
        self.state = state
        self.key = secrets.token_urlsafe(32)


def serve(port: int = 8765, output: str = "ywh_programs.json", delay: float = 0.5,
          open_browser: bool = True) -> int:
    if not UI_FILE.is_file():
        print(f"[-] Missing {UI_FILE}", file=sys.stderr)
        return 1
    try:
        server = UIServer(port, State(output, delay))
    except OSError as exc:
        print(f"[-] Could not listen on 127.0.0.1:{port} ({exc}). Try --port 0.", file=sys.stderr)
        return 1

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"[+] UI running at {url}  (Ctrl+C to quit)", file=sys.stderr)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[*] Bye.", file=sys.stderr)
    finally:
        server.server_close()
    return 0
