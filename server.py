"""Live viewer + sync server for the visa bulletin tracker.

Serves the tracker HTML page, provides a /bulletins.json endpoint, and
periodically syncs fresh bulletin data from the GitHub raw URL so the
local copy always matches what the workflow committed.
"""
import base64
import http.server
import json
import os
import socketserver
import threading
import time
import urllib.request
import urllib.error

PORT = 8000
ROOT = os.path.dirname(os.path.abspath(__file__))

# Source of truth: the bulletins.json committed by the GitHub Actions
# workflow on the main branch.
REMOTE_URL = "https://api.github.com/repos/santoshphuyala/Us-visa-bulletin-/contents/bulletins.json?ref=main"
SYNC_INTERVAL = 3600  # refresh every hour

_local_data = None
_last_sync = 0
_sync_lock = threading.Lock()


def sync_remote():
    """Fetch bulletins.json from GitHub and write it locally.

    Uses the GitHub contents API (api.github.com) which is reachable
    from the sandbox.  Returns True on success.
    """
    global _local_data, _last_sync
    req = urllib.request.Request(REMOTE_URL, headers={
        "User-Agent": "visa-bulletin-tracker",
        "Accept": "application/vnd.github.v3+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = base64.b64decode(data["content"]).decode("utf-8")
        with open(os.path.join(ROOT, "bulletins.json"), "w") as f:
            f.write(content)
        _local_data = content
        _last_sync = time.time()
        print(f"[sync] fetched {len(json.loads(content)['records'])} records from GitHub")
        return True
    except Exception as e:
        print(f"[sync] failed: {e}")
        # Fall back to existing local file.
        if _local_data:
            return False
        try:
            with open(os.path.join(ROOT, "bulletins.json"), "r") as f:
                _local_data = f.read()
        except FileNotFoundError:
            pass
        return False


def sync_loop():
    """Background thread that syncs from GitHub on an interval."""
    while True:
        sync_remote()
        time.sleep(SYNC_INTERVAL)


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            with open(os.path.join(ROOT, "visa_bulletin_tracker.html"), "rb") as f:
                self.wfile.write(f.read())
            return

        if self.path == "/bulletins.json":
            # Serve the latest synced data (or fetch on demand).
            with _sync_lock:
                data = _local_data
            if not data:
                sync_remote()
                with _sync_lock:
                    data = _local_data
            if data:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data.encode("utf-8"))
            else:
                self.send_response(503)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"bulletins.json not available yet")
            return

        if self.path == "/sync":
            # Trigger an immediate sync.
            success = sync_remote()
            self.send_response(200 if success else 502)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": success}).encode("utf-8"))
            return

        # Serve other static files (viewer.html, etc.)
        super().do_GET()

    def log_message(self, fmt, *args):
        print(f"[http] {self.address_string()} - {fmt % args}")


if __name__ == "__main__":
    os.chdir(ROOT)

    # Initial sync on startup.
    sync_remote()

    # Start the background sync thread.
    threading.Thread(target=sync_loop, daemon=True).start()

    with socketserver.TCPServer(("0.0.0.0", PORT), Handler) as httpd:
        print(f"Serving tracker on http://0.0.0.0:{PORT}")
        print(f"Sync source: {REMOTE_URL}")
        print(f"Sync interval: {SYNC_INTERVAL}s")
        httpd.serve_forever()
