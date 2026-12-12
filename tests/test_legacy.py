import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from library import legacy


def word(path, *lines):
    body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("word/document.xml",
                      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                      f"<w:body>{body}</w:body></w:document>")


class LegacyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.old = base / "old"
        self.old.mkdir()
        self.new = base / "new"

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output), patch.dict(os.environ, {"DY_LIBRARY_HOME": str(self.new)}):
            status = legacy.main([str(self.old), *args])
        return status, output.getvalue()

    def test_project_preview_and_repeat(self):
        for name in ("transcripts", "word", "更改后的目录", "文献"):
            (self.old / name).mkdir()
        settings = {"private": "SECRET", "paths": {"transcript_dir": "更改后的目录"}}
        (self.old / "config.json").write_text(json.dumps(settings), encoding="utf-8-sig")
        stem = "示例_甲_2025-06-08 13-14-15"
        body = "[00:01 → 00:05] 样例正文"
        (self.old / "更改后的目录" / f"{stem}.TXT").write_text(body, encoding="utf-8")
        word(self.old / "word" / f"{stem}.docx", "不带时间的副本")
        word(self.old / "word" / f"{stem}_金融分析.docx", "不应导入的分析")
        word(self.old / "文献" / "其他.docx", "不应导入的报告")
        (self.old / "transcripts" / "过期.txt").write_text("不应导入", encoding="utf-8")
        before = {p: p.read_bytes() for p in self.old.rglob("*") if p.is_file()}
        status, output = self.cli()
        self.assertEqual(status, 0)
        self.assertIn(stem + ".TXT", output)
        self.assertNotIn("样例正文", output)
        self.assertNotIn("SECRET", output)
        self.assertFalse(self.new.exists())
        self.assertEqual(self.cli("--apply", "--kind", "live")[0], 0)
        status, output = self.cli("--apply", "--kind", "live")
        self.assertEqual(status, 0)
        self.assertIn("重复 1 份", output)
        lib = legacy.Library(self.new)
        with lib.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sources").fetchone()[0], 1)
        saved = lib.source(1)
        self.assertEqual(saved["kind"], "live")
        self.assertEqual(saved["creator"], "示例_甲")
        self.assertEqual(saved["date"], "2025-06-08")
        self.assertEqual(saved["tags"], ["旧版导入"])
        self.assertEqual(saved["transcript"], body)
        self.assertEqual(saved["segments"][0]["start_ms"], 1000)
        self.assertEqual(before, {p: p.read_bytes() for p in self.old.rglob("*") if p.is_file()})

    def test_plain_folder_word_fallback_and_ignored_files(self):
        for name in ("prompt.txt", "prompt_career.txt", "requirements.txt", "README.txt",
                     "文字_求职分析.docx", "~$草稿.docx", "录制.mp4", "日期_分析报告.txt"):
            (self.old / name).write_bytes(b"skip")
        stem = "示例_20250102_120030_访谈"
        (self.old / f"{stem}.txt").write_bytes(b"")
        word(self.old / f"{stem}.docx", "示例", "转录日期：2025-01-02 12:40  |  工具：Douyin-to-Text", "正文")
        dest = self.new.parent / "specified"
        status, output = self.cli("--apply", "--data", str(dest))
        self.assertEqual(status, 0)
        self.assertIn("导入 1 份", output)
        self.assertFalse(self.new.exists())
        row = legacy.Library(dest).source(1)
        self.assertEqual(row["title"], "访谈")
        self.assertEqual(row["date"], "2025-01-02")
        self.assertEqual(row["kind"], "video")
        self.assertEqual(row["transcript"], "正文")

    def test_broken_document_does_not_block_others(self):
        (self.old / "a.docx").write_bytes(b"bad")
        (self.old / "b.txt").write_text("正常", encoding="utf-8")
        status, output = self.cli("--apply")
        self.assertEqual(status, 1)
        self.assertIn("失败 1 份", output)
        self.assertEqual(legacy.Library(self.new).source(1)["title"], "b")

    def test_missing_outputs_never_scan_config_folder(self):
        (self.old / "config.json").write_text("{", encoding="utf-8")
        (self.old / "private.txt").write_bytes(b"skip")
        self.assertEqual(self.cli("--apply")[0], 2)
        self.assertFalse(self.new.exists())

    def test_date_only_and_unknown(self):
        self.assertEqual(legacy.metadata("2025-03-14 12-23-45")["creator"], "")
        self.assertEqual(legacy.metadata("2025-03-14 12-23-45")["date"], "2025-03-14")
        self.assertEqual(legacy.metadata("2025-02-30")["date"], "")
        self.assertEqual(legacy.metadata("示例标题"), {"creator": "", "date": "", "title": "示例标题"})
