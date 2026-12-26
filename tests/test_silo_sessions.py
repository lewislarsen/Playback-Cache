"""Contract tests for the actual Silo polling and TEST helper; no Unraid mounts."""
import json
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SCRIPT = Path(__file__).resolve().parents[1] / "src-playback-cache/scripts/silo_sessions"
KEY = "sa_test_key"
CURSOR = "opaque+/=cursor"


def page(items, cursor=None):
    return {"items": items, "page": {"has_more": cursor is not None, "next_cursor": cursor}}


def session(item, file, kind="movie", **extra):
    return {"media_item_id": item, "media_file_id": file, "media_type": kind, **extra}


def catalog(item, *versions):
    return {"content_id": item, "versions": [
        {"file_id": file, "file_path": path} for file, path in versions
    ]}


class MockSilo(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        self.server.calls.append((parts.path, query, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != "Bearer " + KEY:
            status, payload = 401, {}
        elif parts.path == "/api/v2/admin/sessions":
            status, payload = self.server.sessions(query)
        elif parts.path == "/api/v2/admin/catalog/capabilities":
            status, payload = 200, self.server.capabilities
        elif parts.path == "/api/v2/admin/catalog/items" and query.get("include_file_paths") == ["true"]:
            status, payload = self.server.catalog(query)
        else:
            status, payload = 404, {}
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())


class SiloTests(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockSilo)
        self.httpd.calls = []
        self.httpd.capabilities = {"item_listing": True, "item_file_paths": True}
        self.httpd.sessions = lambda query: (200, page([]))
        self.httpd.catalog = lambda query: (200, page([]))
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()

    def run_helper(self, mode="playing", key=KEY, address="127.0.0.1", port=None):
        return subprocess.run(
            ["bash", str(SCRIPT), address, str(port if port is not None else self.httpd.server_port), mode],
            input=key + "\n", text=True, capture_output=True, timeout=15,
        )

    def test_explicit_http_addresses(self):
        for address in ("http://127.0.0.1", f"http://127.0.0.1:{self.httpd.server_port}/"):
            result = self.run_helper("test", address=address)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_helper("test", address="http://127.0.0.1:1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("does not match", result.stderr)

    def test_explicit_https_never_downgrades(self):
        result = self.run_helper("test", address="https://127.0.0.1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("curl exit", result.stderr)
        self.assertIn("https://127.0.0.1", result.stderr)
        self.assertEqual(self.httpd.calls, [])
        self.assertNotIn(KEY, result.stderr)

    def test_idle_and_test_button(self):
        result = self.run_helper()
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        result = self.run_helper("test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("file path access verified", result.stdout)

    def test_pagination_actual_version_and_episode(self):
        def sessions(query):
            if query.get("cursor") == [CURSOR]:
                return 200, page([session("episode-1", "99", "episode", is_paused=True),
                                  session("movie-1", "22")])
            self.assertNotIn("cursor", query)
            return 200, page([session("movie-1", "22", requested_media_file_id="21"),
                              session("live", "0", "movie"), session("audio", "3", "audiobook")], CURSOR)

        def items(query):
            item = query["content_ids"][0]
            if item == "movie-1":
                return 200, page([catalog(item, ("21", "/media/wrong.mkv"),
                                         ("22", "/media/A & B/movie.mkv"))])
            self.assertEqual(item, "episode-1")
            return 200, page([catalog(item, ("99", "/media/TV/Season 1/Episode 1.mkv"))])

        self.httpd.sessions = sessions
        self.httpd.catalog = items
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "Episode\t/media/TV/Season 1/Episode 1.mkv", "Movie\t/media/A & B/movie.mkv"
        ])
        self.assertEqual(sum(call[0].endswith("/items") for call in self.httpd.calls), 2)
        self.assertTrue(all(call[2] == "Bearer " + KEY for call in self.httpd.calls))

    def test_missing_or_unusable_path_never_guesses(self):
        self.httpd.sessions = lambda q: (200, page([
            session("a", "1"), session("b", "2"), session("c", "3"),
            session("d", "4"), session("e", "5"), session("f", "6")]))
        versions = {
            "a": [("99", "/media/wrong.mkv")], "b": [("2", "/media/../unsafe.mkv")],
            "c": [("3", "/media/with\nnewline.mkv")],
            "d": [("4", "/one.mkv"), ("4", "/two.mkv")],
            "e": [("5", None)], "f": [("6", "/media/valid.mkv")],
        }
        self.httpd.catalog = lambda q: (200, page([catalog(q["content_ids"][0], *versions[q["content_ids"][0]])]))
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Movie\t/media/valid.mkv\n")

    def test_auth_and_path_permissions(self):
        rejected = self.run_helper("test", key="wrong")
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("HTTP 401", rejected.stderr)
        self.httpd.catalog = lambda q: (403, {})
        rejected = self.run_helper("test")
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("HTTP 403", rejected.stderr)
        self.httpd.capabilities["item_file_paths"] = False
        rejected = self.run_helper("test")
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("file paths unavailable", rejected.stderr)

    def test_failed_second_page_discards_first_page(self):
        self.httpd.sessions = lambda q: (503, {}) if "cursor" in q else (200, page([session("a", "1")], CURSOR))
        result = self.run_helper()
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("HTTP 503", result.stderr)

    def test_catalog_failure_discards_prior_results(self):
        self.httpd.sessions = lambda q: (200, page([session("a", "1"), session("b", "2")]))
        self.httpd.catalog = lambda q: (200, page([catalog("a", ("1", "/media/a.mkv"))])) if q["content_ids"] == ["a"] else (503, {})
        result = self.run_helper()
        self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_repeated_cursor_and_wrong_response(self):
        self.httpd.sessions = lambda q: (200, page([], CURSOR))
        failed = self.run_helper()
        self.assertEqual(failed.returncode, 2)
        self.assertIn("Repeated Silo session cursor", failed.stderr)
        self.httpd.sessions = lambda q: (200, [])
        failed = self.run_helper()
        self.assertEqual(failed.returncode, 2)


if __name__ == "__main__":
    unittest.main()
