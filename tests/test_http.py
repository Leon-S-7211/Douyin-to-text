"""Exercise the real loopback HTTP server, SQLite and file streaming without a model."""
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from library.server import Server, media


MEDIA = b"test-media-only-0123456789"
LIVE = """1
00:00:00,000 --> 00:00:04,000
开场

2
00:00:04,100 --> 00:00:08,000
案例一：应届求职

3
00:00:08,000 --> 00:00:11,500
问题：如何准备校招？

4
00:00:11,500 --> 00:00:15,000
建议：先做一份作品集。

5
00:00:15,000 --> 00:00:17,000
案例二：转岗
"""
ASR = [{"start_ms": 10, "end_ms": 2512, "text": "本地转写示例"}]


class HTTPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.server = Server(self.root / "data", 0)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=None, *, status=200, headers=None, trusted=True):
        options = {"X-Library": "1"} if trusted else {}
        if data is not None and not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
            options["Content-Type"] = "application/json"
        options.update(headers or {})
        with closing(HTTPConnection(*self.server.server_address, timeout=5)) as conn:
            url = path if path.startswith("/") else "/api/" + path
            conn.request(method, url, body=data, headers=options)
            response = conn.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, f"{method} {path} {content[:250]!r}")
            self.headers = response.headers
            if content and self.headers.get_content_type() == "application/json":
                return json.loads(content)
            return content

    def upload_media(self):
        return self.request("POST", "media?ext=.mp4", MEDIA, status=201)["media"]

    def video(self):
        row = self.request("POST", "sources", {"title": "访谈", "media": self.upload_media()}, status=201)
        return f"sources/{row['id']}"

    def wait_for_job(self, path):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.request("GET", path)
            if job["status"] in ("done", "error"):
                return job
            time.sleep(0.01)
        self.fail("后台转录未在 5 秒内结束")

    def test_startup_and_request_guards(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertGreater(self.server.server_port, 0)
        index = self.request("GET", "/", trusted=False)
        self.assertEqual(self.headers.get_content_type(), "text/html")
        self.assertIn(b"/app.js", index)
        self.assertIn(b"/api/backup", index)
        self.assertIn(b"<svg", self.request("GET", "/icon.svg", trusted=False))
        self.request("GET", "/data/library.sqlite3", status=404, trusted=False)
        self.assertEqual(self.request("GET", "catalog", trusted=False)["sources"], 0)
        self.assertEqual(self.headers["Cache-Control"], "no-store")
        self.assertEqual(self.headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(self.request("HEAD", "catalog"), b"")
        self.request("GET", "catalog", headers={"Host": "elsewhere.invalid"}, status=403)
        self.request("GET", "backup", headers={"Origin": "https://elsewhere.invalid"}, status=403)
        payload = {"title": "测试", "note": "未保存"}
        self.request("POST", "sources", payload, status=403, trusted=False)
        self.request("POST", "sources", payload, status=403, headers={"Origin": "null"})
        self.assertEqual(self.request("GET", "catalog")["sources"], 0)

    def test_import_search_review_and_backup(self):
        text = self.request("POST", "document?ext=.srt", LIVE.encode("utf-8-sig"))["text"]
        payload = {"kind": "live", "title": "求职答疑", "creator": "示例讲师", "tags": ["就业"],
                   "date": "2026-05-09", "transcript": text, "media": self.upload_media()}
        source = self.request("POST", "sources", payload, status=201)
        path = f"sources/{source['id']}"
        self.assertEqual(len(source["segments"]), 5)
        self.request("POST", "sources", payload, status=409)
        qs = urlencode({"q": "作品集", "kind": "live", "creator": "示例讲师", "tag": "就业"})
        result = self.request("GET", "sources?" + qs)
        self.assertEqual(result["total"], 1)
        self.assertIn("作品集", result["items"][0]["preview"])
        candidates = self.request("GET", path + "/suggestions")
        self.assertEqual(len(candidates), 2)
        self.assertEqual(self.request("GET", "catalog")["cases"], 0)
        data = {**candidates[0], "source_id": source["id"], "tags": ["应届生"]}
        case = self.request("POST", "cases", data, status=201)
        self.assertEqual((case["start_ms"], case["end_ms"]), (4100, 15000))
        self.assertEqual(case["quote"], "案例一：应届求职\n问题：如何准备校招？\n建议：先做一份作品集。")
        self.assertEqual(case["media"], source["media"])
        self.request("POST", "cases", data, status=409)
        self.assertEqual(len(self.request("GET", path + "/suggestions")), 1)
        case_path = f"cases/{case['id']}"
        edit = {"revision": case["revision"], "note": "复核完成"}
        edited = self.request("PUT", case_path, edit)
        self.request("PUT", case_path, edit, status=409)
        qs = urlencode({"q": "复核", "tag": "应届生", "source_id": source["id"]})
        self.assertEqual(self.request("GET", "cases?" + qs)["items"][0]["id"], case["id"])
        self.assertEqual(self.request("GET", path)["cases"][0]["id"], case["id"])

        backup = self.request("GET", "backup")
        self.assertIn("attachment", self.headers["Content-Disposition"])
        restored = self.root / "restored.sqlite3"
        restored.write_bytes(backup)
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) FROM segments").fetchone(), (5,))
            self.assertEqual(db.execute("SELECT note FROM cases").fetchone(), ("复核完成",))
            self.assertEqual(db.execute("SELECT transcript,media FROM sources").fetchone(),
                             (text.strip(), source["media"]))

        revision = {"revision": source["revision"]}
        self.request("DELETE", path, revision, status=409)
        self.request("PUT", path, {**revision, "kind": "video"}, status=400)
        self.request("DELETE", case_path, {"revision": case["revision"]}, status=409)
        self.request("DELETE", case_path, {"revision": edited["revision"]})
        self.request("DELETE", path, revision)
        self.request("GET", path, status=404)
        self.assertEqual((self.server.library.media / source["media"]).read_bytes(), MEDIA)

    def test_invalid_inputs_leave_saved_source_unchanged(self):
        self.request("POST", "document?ext=.pdf", b"file", status=400)
        self.request("POST", "media?ext=.txt", MEDIA, status=400)
        self.request("POST", "sources", [], status=400)
        self.request("POST", "sources", {"title": "示例", "url": "file:///a"}, status=400)
        self.request("POST", "sources", {"title": "示例", "media": "a"*64 + ".mp4"}, status=400)
        row = self.request("POST", "sources", {"title": "短片", "transcript": "保留原稿"}, status=201)
        path = f"sources/{row['id']}"
        self.request("POST", "cases", {"title": "非直播", "source_id": row["id"]}, status=400)
        self.request("GET", path + "/suggestions", status=400)
        self.request("GET", path + "/media", status=404)
        for raw in (" ", "[00:30 → 00:20] 错误"):
            self.request("PUT", path, {"transcript": raw, "revision": row["revision"]}, status=400)
        self.request("PUT", path, {"note": "未带版本"}, status=409)
        self.request("DELETE", path, {"revision": True}, status=409)
        self.request("DELETE", path, {"revision": row["revision"]}, status=403, trusted=False)
        self.assertEqual(self.request("GET", path), row)

    def test_media_playback_ranges(self):
        path = self.video() + "/media"
        self.assertEqual(self.request("GET", path), MEDIA)
        self.assertEqual(self.request("HEAD", path), b"")
        self.assertEqual(self.headers["Content-Length"], str(len(MEDIA)))
        self.assertEqual(self.request("GET", path, headers={"Range": "bytes=3-8"}, status=206),
                         MEDIA[3:9])
        self.assertEqual(self.headers["Content-Range"], f"bytes 3-8/{len(MEDIA)}")
        self.assertEqual(self.request("GET", path, headers={"Range": "bytes=-3"}, status=206),
                         MEDIA[-3:])
        self.request("GET", path, headers={"Range": "bytes=999-"}, status=416)
        self.assertEqual(self.headers["Content-Range"], f"bytes */{len(MEDIA)}")

    def test_uploads_above_the_small_request_buffer(self):
        body = MEDIA * 50000
        transcript = "这是一段用于校验流式上传的长文本。" * 3000
        self.assertGreater(len(body), 1024**2)
        self.assertGreater(len(transcript.encode()), 64 * 1024)
        name = self.request("POST", "media?ext=.mp3", body, status=201)["media"]
        doc = self.request("POST", "document?ext=.txt", transcript.encode())
        row = self.request("POST", "sources", {"title": "长录音", "media": name,
                                              "transcript": doc["text"]}, status=201)
        self.assertEqual(row["transcript"], transcript)
        self.assertEqual(self.request("GET", f"sources/{row['id']}/media"), body)

    def test_transcription_failure_retry_and_protection(self):
        path = self.video()
        job = path + "/transcribe"
        self.assertEqual(self.request("GET", job)["status"], "idle")
        with patch.object(media, "available", return_value=False):
            self.request("POST", job, status=400)
        with patch.object(media, "available", return_value=True), patch.object(
                media, "transcribe", side_effect=[RuntimeError("示例错误"), ASR]) as mock:
            self.request("POST", job, {}, status=202)
            self.assertEqual(self.wait_for_job(job)["status"], "error")
            self.assertEqual(self.request("GET", path)["transcript"], "")
            self.request("POST", job, status=202)
            self.assertEqual(self.wait_for_job(job)["status"], "done")
            self.assertEqual(self.request("GET", path)["segments"], ASR)
            self.request("POST", job, status=400)
            self.assertEqual(mock.call_count, 2)

    def test_background_job_cannot_overwrite_a_newer_edit(self):
        path = self.video()
        job = path + "/transcribe"
        started, release = threading.Event(), threading.Event()

        def fake_transcribe(file, *, progress):
            progress(35)
            started.set()
            if not release.wait(5):
                raise RuntimeError("超时")
            return ASR

        with patch.object(media, "available", return_value=True), patch.object(
                media, "transcribe", side_effect=fake_transcribe):
            self.request("POST", job, status=202)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.request("GET", job)["progress"], 35)
                self.request("POST", job, status=409)
                manual = {"revision": self.request("GET", path)["revision"], "transcript": "人工校对稿"}
                self.request("PUT", path, manual)
            finally:
                release.set()
            self.assertEqual(self.wait_for_job(job)["status"], "error")
            self.assertEqual(self.request("GET", path)["transcript"], "人工校对稿")


if __name__ == "__main__":
    unittest.main()
