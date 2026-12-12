import io
import unittest
import zipfile
from unittest.mock import patch

from library.text import excerpt, format_time, parse_transcript, read_document, suggest_cases


class TranscriptTests(unittest.TestCase):
    def test_original_and_hour_formats(self):
        self.assertEqual(parse_transcript(
            "\ufeff[00:12 → 00:18] 你好\r\n[61:00 → 01:01:01] 结束"
        ), [
            {"start_ms": 12000, "end_ms": 18000, "text": "你好"},
            {"start_ms": 3660000, "end_ms": 3661000, "text": "结束"},
        ])

    def test_legacy_subsecond_rounding_does_not_drop_text(self):
        segments = parse_transcript("[00:00 → 00:00] 嗯\n[00:00 → 00:02] 好")
        self.assertEqual(excerpt(segments, 0, 1), "嗯\n好")

    def test_srt_multiline(self):
        result = parse_transcript(
            "1\n00:00:00,125 --> 00:00:02,400\n<i>甲</i>\n乙\n\n"
            "2\n00:00:02,400 --> 00:00:02,499\n三 &amp; 四\n"
        )
        self.assertEqual(result, [
            {"start_ms": 125, "end_ms": 2400, "text": "甲\n乙"},
            {"start_ms": 2400, "end_ms": 2499, "text": "三 & 四"},
        ])

    def test_vtt_settings_and_notes(self):
        result = parse_transcript(
            "WEBVTT 演示\nLanguage: zh-CN\n\nNOTE 忽略\n注释\n\n"
            "segment-a\n00:01.000 --> 00:02.500 line:0 align:start\n"
            "<v 老师>第一句</v>\n\n00:03.00 --> 00:05.4\n<c.zh>下一句</c>\n"
        )
        self.assertEqual(result, [
            {"start_ms": 1000, "end_ms": 2500, "text": "老师：第一句"},
            {"start_ms": 3000, "end_ms": 5400, "text": "下一句"},
        ])

    def test_point_cues(self):
        result = parse_transcript("【00：12】开头\n(00:15) 第二段\n1:00:00.010：收尾")
        self.assertEqual([(s["start_ms"], s["end_ms"]) for s in result],
                         [(12000, 15000), (15000, 3600010), (3600010, None)])
        self.assertEqual(result[-1]["text"], "收尾")

    def test_spoken_time_is_not_a_new_subtitle(self):
        text = "1\n00:00:01,000 --> 00:00:05,000\n12:30 集合\n请准时到场。"
        self.assertEqual(parse_transcript(text), [
            {"start_ms": 1000, "end_ms": 5000, "text": "12:30 集合\n请准时到场。"},
        ])

    def test_bad_times_show_line(self):
        for bad in ["00:63 错", "[00:12 → 00:09] 错", "[00:01 --> ] 错",
                    "00:01.1111 --> 00:04", "01:60:00", "00:02 --> xx", "[-00:10] 错",
                    "00:xx --> 00:09", "1001:00:00 错"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "第 2 行"):
                parse_transcript("说明\n" + bad)

    def test_plain_text_and_no_time(self):
        self.assertEqual(parse_transcript(" \n\r\n"), [])
        segments = parse_transcript("【求职】\n\n上班时间 9:00\n2026年\n123")
        self.assertTrue(all(s["start_ms"] is None and s["end_ms"] is None for s in segments))
        self.assertEqual(excerpt(segments, None, None), "【求职】\n上班时间 9:00\n2026年\n123")
        self.assertEqual(excerpt(segments, 0, 300), "")

    def test_half_open_intervals(self):
        cues = parse_transcript("[00:00] 甲\n[00:03] 乙\n[00:06] 丙")
        self.assertEqual(excerpt(cues, 3000, 6000), "乙")
        self.assertEqual(excerpt(cues, 2500, 4000), "甲\n乙")
        self.assertEqual(excerpt(cues, None, 3000), "甲")
        self.assertEqual(excerpt(cues, 6000, None), "丙")
        self.assertEqual(excerpt(cues, 3500, 3500), "")
        with self.assertRaises(ValueError):
            excerpt(cues, 8000, 0)

    def test_format_time(self):
        for ms, expected in [(0, "00:00"), (3021, "00:03.021"),
                             (3620250, "01:00:20.250"), (360000000, "100:00:00")]:
            self.assertEqual(format_time(ms), expected)
            self.assertEqual(parse_transcript(f"{expected} 标题")[0]["start_ms"], ms)
        with self.assertRaises(ValueError):
            format_time(-1)


class DocumentTests(unittest.TestCase):
    @staticmethod
    def docx(body):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", body.encode("utf-8"))
        return buf.getvalue()

    def test_read_text(self):
        for encoding in ("utf-8-sig", "gb18030", "utf-16"):
            for ext in (".txt", ".SRT", "VTT", "字幕.md"):
                self.assertEqual(read_document("字幕".encode(encoding), ext), "字幕")
        for data, ext in ((b"\0unused", ".txt"), (b"x", "docx"), (b"a", "exe")):
            with self.assertRaises(ValueError):
                read_document(data, ext)

    def test_word_runs_breaks_and_paragraphs(self):
        data = self.docx(
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>第</w:t><w:t>一</w:t><w:br/><w:t>二</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>三</w:t><w:tab/><w:t>四</w:t></w:r></w:p></w:body></w:document>'
        )
        self.assertEqual(read_document(data, ".docx"), "第一\n二\n三\t四")

    def test_word_size_and_xml_safety(self):
        with patch("library.text._MAX_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "解压"):
                read_document(self.docx("<t>" + "a" * 8192 + "</t>"), "docx")
        with self.assertRaisesRegex(ValueError, "DTD"):
            read_document(self.docx('<!DOCTYPE t [<!ENTITY a "boom">]><t>&a;</t>'), ".docx")
        with self.assertRaises(ValueError):
            read_document(self.docx("<t>"), "docx")


class CaseTests(unittest.TestCase):
    def test_numbered_cases_and_explicit_fields(self):
        cues = parse_transcript(
            "[00:00] 开场\n[00:10] 【案例一】应届求职\n[00:15] 问题：从哪儿投？\n"
            "[00:25] 主播建议：先看校招。\n[00:30] 第2位连麦\n"
            "[00:45] 背景：转行\n[00:50] 怎么准备？\n[01:00] 我建议先做作品。\n"
            "[01:20] 连麦结束\n[01:22] 其他内容"
        )
        self.assertEqual(suggest_cases(cues), [
            {"title": "应届求职", "question": "从哪儿投？", "background": "应届求职",
             "advice": "先看校招。", "start_ms": 10000, "end_ms": 30000},
            {"title": "怎么准备？", "question": "怎么准备？", "background": "转行",
             "advice": "我建议先做作品。", "start_ms": 30000, "end_ms": 80000},
        ])

    def test_spoken_transition_and_missing_advice(self):
        cues = parse_transcript("主播：好的，我们接下一位同学。\n要转行吗？\n有请下一位\n背景：大四")
        result = suggest_cases(cues)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["question"], "要转行吗？")
        self.assertEqual(result[1]["question"], "")
        self.assertEqual(result[1]["advice"], "")
        self.assertIsNone(result[0]["start_ms"])
        self.assertIsNone(result[1]["end_ms"])

    def test_greeting_not_used_as_title_and_fields_with_brackets(self):
        segments = parse_transcript("有请下一位连麦的同学，你好！\n【背景】应届硕士\n【问题】：如何择业？")
        case, = suggest_cases(segments)
        self.assertEqual(case["title"], "如何择业？")
        self.assertEqual(case["background"], "应届硕士")

    def test_candidates_have_valid_time_ranges(self):
        candidates = suggest_cases(parse_transcript(
            "案例一：旧资料\n[00:00 → 00:02] 补充说明\n[00:02 → 00:02] 案例二：新资料"
        ))
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in candidates],
                         [(None, None), (2000, None)])

    def test_no_unsupported_guesses(self):
        for text in ("", "你是怎么想的？\n建议先实习。", "案例分析课\n下一个项目\n连麦怎么操作？",
                     "这是一个案例\n下一位领导知道", "下一位"):
            self.assertEqual(suggest_cases(parse_transcript(text)), [])


if __name__ == "__main__":
    unittest.main()
