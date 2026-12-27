"""Live viewer + sync server for the visa bulletin tracker.

Serves the tracker page (index.html), provides a /bulletins.json
endpoint, and periodically syncs fresh bulletin data from the GitHub
raw URL so the local copy always matches what the workflow committed.

Security notes:
- Binds to 127.0.0.1 by default.  Set HOST=0.0.0.0 only when you
  deliberately want LAN/preview exposure (see README).
- Only an allowlist of static files is served; repository source,
  tests, logs and .git are never exposed, and there are no directory
  listings.
- /sync is POST-only (a GET must not cause a write).
- Synced data is validated before it replaces the local file, and
  the write is atomic.

Environment:
- HOST (default 127.0.0.1), PORT (default 8000)
- BULLETINS_REMOTE_URL (default: this repo's bulletin file on main)
- SYNC_INTERVAL (seconds, default 3600)
"""
import http.server
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import urllib.error

PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "127.0.0.1")
ROOT = os.path.dirname(os.path.abspath(__file__))

# Source of truth: the bulletins.json committed by the GitHub Actions
# workflow on the main branch.  The raw URL avoids the Contents API
# (base64 envelope and its 1 MB ceiling on returned content).
REMOTE_URL = os.environ.get(
    "BULLETINS_REMOTE_URL",
    "https://raw.githubusercontent.com/santoshphuyala/Us-visa-bulletin-/main/bulletins.json",
)
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL", "3600"))  # refresh hourly by default

ALLOWED_STATIC = {"index.html", "visa_bulletin_tracker.html", "bulletins.json"}

_local_data = None
_last_sync = 0
_sync_lock = threading.Lock()


def allowed_static_path(request_path):
    """Return the allowlisted filename for a request path, else None."""
    path = urllib.parse.urlparse(request_path).path
    name = path.lstrip("/")
    if not name or "/" in name or name not in ALLOWED_STATIC:
        return None
    return name


def sync_remote():
    """Fetch bulletins.json from GitHub and write it locally.

    The whole fetch-validate-write cycle runs under _sync_lock so the
    background thread, on-demand loads and /sync can never interleave
    writes.  Invalid payloads never replace the existing file.
    Returns True on success.
    """
    global _local_data, _last_sync
    req = urllib.request.Request(REMOTE_URL, headers={
        "User-Agent": "visa-bulletin-tracker",
        "Accept": "application/json",
    })
    with _sync_lock:
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                content = resp.read().decode("utf-8")
            data = json.loads(content)
            if not isinstance(data, dict) or not isinstance(data.get("records"), list):
                raise ValueError("remote payload is not a bulletins dataset")
            tmp = os.path.join(ROOT, "bulletins.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp, os.path.join(ROOT, "bulletins.json"))
            _local_data = content
            _last_sync = time.time()
            print(f"[sync] fetched {len(data['records'])} records from GitHub")
            return True
        except Exception as e:
            print(f"[sync] failed: {e}")
            # Fall back to existing local file.
            if _local_data:
                return False
            try:
                with open(os.path.join(ROOT, "bulletins.json"), encoding="utf-8") as f:
                    _local_data = f.read()
            except FileNotFoundError:
                pass
            return False


def sync_loop():
    """Background thread that syncs from GitHub on an interval."""
    while True:
        sync_remote()
        time.sleep(SYNC_INTERVAL)


def _serve_file(handler, filename, content_type):
    try:
        with open(os.path.join(ROOT, filename), "rb") as f:
            body = f.read()
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        handler.send_error(404, "Not found")
        return
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(http.server.BaseHTTPRequestHandler):
    def _path(self):
        return urllib.parse.urlparse(self.path).path

    def do_GET(self):
        path = self._path()

        if path in ("/", "/index.html"):
            _serve_file(self, "index.html", "text/html; charset=utf-8")
            return

        if path == "/bulletins.json":
            with _sync_lock:
                data = _local_data
            if not data:
                sync_remote()
                with _sync_lock:
                    data = _local_data
            if data:
                body = data.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(503)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"bulletins.json not available yet")
            return

        if path == "/sync":
            self.send_response(405)
            self.send_header("Allow", "POST")
            self.end_headers()
            self.wfile.write(b"use POST /sync")
            return

        name = allowed_static_path(path)
        if name == "bulletins.json":
            _serve_file(self, name, "application/json")
        elif name is not None:
            _serve_file(self, name, "text/html; charset=utf-8")
        else:
            self.send_error(404, "Not found")

    def do_POST(self):
        if self._path() != "/sync":
            self.send_error(404, "Not found")
            return
        success = sync_remote()
        self.send_response(200 if success else 502)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": success}).encode("utf-8"))

    def log_message(self, fmt, *args):
        print(f"[http] {self.address_string()} - {fmt % args}")


class TrackerServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    # Initial sync on startup.
    sync_remote()

    # Start the background sync thread.
    threading.Thread(target=sync_loop, daemon=True).start()

    with TrackerServer((HOST, PORT), Handler) as httpd:
        print(f"Serving tracker on http://{HOST}:{PORT}")
        print(f"Sync source: {REMOTE_URL}")
        print(f"Sync interval: {SYNC_INTERVAL}s")
        httpd.serve_forever()
