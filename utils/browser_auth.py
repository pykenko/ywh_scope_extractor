"""
Grab an authenticated YesWeHack session token from your logged-in browser.

How it works:
  1. A one-shot HTTP server starts on 127.0.0.1 (random port + random nonce).
  2. You paste a JS snippet into the DevTools console on yeswehack.com.
  3. The snippet finds the session token (JWTs in localStorage/sessionStorage)
     and opens http://127.0.0.1:<port>/#<payload> in a new tab.
     yeswehack.com's CSP blocks fetch/forms to localhost, but not opening a tab.
     The #fragment is never sent over the network or written to server logs.
  4. That local page posts the payload back to this server, which checks the
     nonce and hands the candidates to the extractor.
  If the popup is blocked, the snippet copies the token to your clipboard and
  you can paste it straight into the terminal instead.
"""

from __future__ import annotations

import base64
import json
import secrets
import select
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

_RECEIVER_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>ywh-extractor</title>
<style>body{font:16px system-ui;margin:4em;color:#222}</style></head>
<body><p id="m">Sending token to the extractor...</p>
<script>
const h = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
fetch("/submit", {method: "POST", headers: {"Content-Type": "text/plain"}, body: h})
  .then(r => r.text())
  .then(t => { document.getElementById("m").textContent = t; })
  .catch(e => { document.getElementById("m").textContent = "Failed: " + e; });
</script></body></html>"""

_SNIPPET = r"""(() => {
  const URL_ = "%(url)s", NONCE = "%(nonce)s";
  const JWT = /eyJ[\w-]+\.[\w-]+\.[\w-]+/g;
  const found = new Set();
  for (const store of [localStorage, sessionStorage]) {
    for (let i = 0; i < store.length; i++) {
      const v = store.getItem(store.key(i)) || "";
      (v.match(JWT) || []).forEach(t => found.add(t));
    }
  }
  (document.cookie.match(JWT) || []).forEach(t => found.add(t));
  const tokens = [...found];
  if (!tokens.length) {
    console.warn("[ywh] No token found in storage. Copy the 'Authorization: Bearer ...' value " +
                 "from any api.yeswehack.com request in the Network tab and paste it into the terminal.");
    return;
  }
  const payload = btoa(JSON.stringify({nonce: NONCE, tokens}))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const w = window.open(URL_ + "#" + payload, "_blank");
  if (w) {
    console.log("[ywh] Sent " + tokens.length + " token candidate(s) to the extractor.");
  } else {
    copy(tokens[0]);
    console.warn("[ywh] Popup blocked - token copied to clipboard. Paste it into the terminal.");
  }
})();"""


def build_snippet(url: str, nonce: str) -> str:
    """Console snippet that opens `url#<payload>` with the token candidates."""
    return _SNIPPET % {"url": url, "nonce": nonce}


def receiver_page(submit_path: str = "/submit") -> str:
    return _RECEIVER_PAGE.replace('"/submit"', json.dumps(submit_path))


def decode_payload(raw: str, nonce: str) -> list[str]:
    """Decode and verify a snippet payload. Raises ValueError on any problem."""
    raw = raw.strip()
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except Exception:
        raise ValueError("Malformed payload.")
    if not secrets.compare_digest(str(payload.get("nonce", "")), nonce):
        raise ValueError("Bad nonce - re-copy the snippet.")
    tokens = [t for t in payload.get("tokens", []) if isinstance(t, str)]
    if not tokens:
        raise ValueError("No tokens in payload.")
    return tokens


class _Handler(BaseHTTPRequestHandler):
    server: "_ReceiverServer"

    def log_message(self, *args):
        pass

    def _reply(self, code: int, body: str, ctype: str = "text/plain; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self._reply(200, _RECEIVER_PAGE, "text/html; charset=utf-8")
        else:
            self._reply(404, "not found")

    def do_POST(self):
        if self.path != "/submit":
            return self._reply(404, "not found")
        length = min(int(self.headers.get("Content-Length", 0)), 64 * 1024)
        raw = self.rfile.read(length).decode(errors="replace")
        try:
            tokens = decode_payload(raw, self.server.nonce)
        except ValueError as exc:
            return self._reply(400, str(exc))
        self.server.result = tokens
        self.server.done.set()
        self._reply(200, "Token received. You can close this tab and go back to the terminal.")


class _ReceiverServer(HTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.nonce = secrets.token_urlsafe(24)
        self.result: list[str] | None = None
        self.done = threading.Event()


def get_browser_tokens(timeout: int = 300) -> list[str]:
    """Run the local receiver, print the console snippet, return token candidates."""
    server = _ReceiverServer()
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    snippet = build_snippet(f"http://127.0.0.1:{port}/", server.nonce)
    err = sys.stderr
    print("\n[*] Log in to https://yeswehack.com in your browser, open DevTools (F12) -> Console,", file=err)
    print("    and paste this snippet (Chrome may ask you to type 'allow pasting' first):\n", file=err)
    print(snippet, file=sys.stdout, flush=True)
    print(f"\n[*] Waiting on 127.0.0.1:{port} (or paste a token here and press Enter)...", file=err)

    can_poll_stdin = sys.stdin.isatty() and sys.platform != "win32"
    try:
        waited = 0.0
        while waited < timeout:
            if server.done.is_set():
                return server.result or []
            if can_poll_stdin:
                ready, _, _ = select.select([sys.stdin], [], [], 0.5)
                if ready:
                    line = sys.stdin.readline().strip()
                    if line.lower().startswith("bearer "):
                        line = line[7:].strip()
                    if line:
                        return [line]
            else:
                server.done.wait(0.5)
            waited += 0.5
        raise TimeoutError(f"No token received within {timeout}s.")
    finally:
        server.shutdown()
        server.server_close()
