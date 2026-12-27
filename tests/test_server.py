"""Tests for server.py: sync validation/atomicity and the static allowlist."""
import json
import os
import tempfile
import unittest
from unittest import mock

import server


class _FakeResponse:
    def __init__(self, body):
        self._body = body if isinstance(body, bytes) else body.encode("utf-8")

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _payload(records):
    return json.dumps({"records": records, "meta": {}})


class TestServerSync(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_root = server.ROOT
        self._old_data = server._local_data
        server.ROOT = self._tmp.name
        server._local_data = None
        self.path = os.path.join(self._tmp.name, "bulletins.json")

    def tearDown(self):
        server.ROOT = self._old_root
        server._local_data = self._old_data
        self._tmp.cleanup()

    def _fake_urlopen(self, body):
        def _open(req, timeout=None):
            return _FakeResponse(body)
        return _open

    def test_valid_payload_replaces_file(self):
        body = _payload([{"m": "2026-12", "type": "FAD", "cat": "F4",
                          "area": "All other (incl. Nepal)", "date": "C"}])
        with mock.patch.object(server.urllib.request, "urlopen",
                               side_effect=self._fake_urlopen(body)):
            self.assertTrue(server.sync_remote())
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["records"][0]["cat"], "F4")
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_invalid_payload_preserves_existing_file(self):
        original = _payload([])
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(original)
        with mock.patch.object(server.urllib.request, "urlopen",
                               side_effect=self._fake_urlopen("not json")):
            self.assertFalse(server.sync_remote())
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), original)

    def test_payload_without_records_preserves_existing_file(self):
        original = _payload([{"m": "2026-12", "type": "FAD", "cat": "F1",
                              "area": "India", "date": "C"}])
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(original)
        with mock.patch.object(server.urllib.request, "urlopen",
                               side_effect=self._fake_urlopen('{"hello": 1}')):
            self.assertFalse(server.sync_remote())
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), original)


class TestStaticAllowlist(unittest.TestCase):
    def test_allowed_files(self):
        self.assertEqual(server.allowed_static_path("/index.html"), "index.html")
        self.assertEqual(server.allowed_static_path("/bulletins.json?v=2"), "bulletins.json")
        self.assertEqual(server.allowed_static_path("/visa_bulletin_tracker.html"),
                         "visa_bulletin_tracker.html")

    def test_everything_else_denied(self):
        for path in ("/server.py", "/fetch_bulletins.py", "/tests/test_server.py",
                     "/.git/config", "/fetch_errors.log", "/", "/../server.py", "/tests/"):
            self.assertIsNone(server.allowed_static_path(path), path)


if __name__ == "__main__":
    unittest.main()
