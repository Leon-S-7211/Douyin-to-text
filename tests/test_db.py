"""Exercise the public SQLite API with isolated, synthetic recordings."""

import io
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from library.db import Conflict, Duplicate, Library
from library.media import store_media


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Library(tmp.name)

    def live(self, **changes):
        return self.db.create_source({
            "title": "周末直播", "creator": "小林", "date": "2026-01-17",
            "kind": "live", "note": "直播笔记", **changes,
        })

    def case(self, source, **changes):
        return self.db.create_case({
            "source_id": source["id"], "title": "第一次投简历", **changes,
        })

    def ids(self, table, **params):
        return [item["id"] for item in self.db.search(table, params)["items"]]

    def test_video_crud_survives_reopening(self):
        row = self.db.create_source({
            "title": "  访谈  ", "url": "https://example.com/video",
            "transcript": "第一句\n第二句", "tags": [" 访谈 ", "", "访谈", "职业"],
        })
        self.assertEqual(row["kind"], "video")
        self.assertEqual(row["title"], "访谈")
        self.assertEqual(row["tags"], ["访谈", "职业"])
        self.assertEqual([s["text"] for s in row["segments"]], ["第一句", "第二句"])
        edited = self.db.create_source({"revision": row["revision"], "note": "已看完"},
                                       row_id=row["id"])
        self.assertEqual(edited["revision"], row["revision"] + 1)
        self.assertEqual(edited["segments"], row["segments"])
        self.assertEqual(edited["url"], row["url"])
        reopened = Library(self.db.folder)
        self.assertEqual(reopened.source(row["id"]), edited)
        reopened.delete("sources", edited["id"], edited["revision"])
        self.assertEqual(self.db.search("sources", {}), {"total": 0, "items": []})
        with self.assertRaises(KeyError):
            self.db.source(row["id"])
        with self.db.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM segments").fetchone()[0], 0)

    def test_required_source_fields_and_metadata(self):
        invalid = [
            {"title": "  "}, {"note": ""}, {"kind": "other"}, {"date": "2026-02-29"},
            {"url": "file:///fake.txt"}, {"url": "https://"}, {"tags": "求职"},
            {"tags": ["多" * 41]}, {"tags": [str(i) for i in range(31)]},
            {"note": "a\x00b"}, {"title": "题" * 301},
        ]
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.live(**fields)
        self.assertEqual(self.db.catalog()["sources"], 0)

    def test_case_edit_relink_and_deletion_protection(self):
        first = self.live()
        second = self.live(title="答疑专场", creator="林老师")
        case = self.case(first, question="实习怎么找？", advice="梳理作品集")
        self.assertEqual(self.db.source(first["id"])["cases"][0]["id"], case["id"])
        self.assertEqual(self.db.search("sources", {"source_id": first["id"]})["items"][0]["case_count"], 1)
        with self.assertRaises(Conflict):
            self.db.delete("sources", first["id"], first["revision"])
        with self.assertRaises(ValueError):
            self.db.create_source({"revision": first["revision"], "kind": "video"},
                                  row_id=first["id"])
        edited = self.db.create_case({
            "revision": case["revision"], "source_id": second["id"], "note": "已复盘",
        }, row_id=case["id"])
        self.assertEqual(edited["question"], case["question"])
        self.assertEqual(edited["source_title"], second["title"])
        self.assertEqual(edited["creator"], second["creator"])
        self.assertEqual(edited["note"], "已复盘")
        self.assertEqual(self.db.source(first["id"])["cases"], [])
        self.db.delete("sources", first["id"], first["revision"])
        self.db.delete("cases", edited["id"], edited["revision"])
        with self.assertRaises(KeyError):
            self.db.case(edited["id"])
        self.db.delete("sources", second["id"], second["revision"])
        self.assertEqual(self.db.catalog()["cases"], 0)

    def test_case_source_must_be_live_and_time_must_be_valid(self):
        video = self.live(kind="video")
        live = self.live()
        for source_id in (None, video["id"], 9999, str(live["id"]), True):
            with self.subTest(sid=source_id), self.assertRaises(ValueError):
                self.case(live, source_id=source_id)
        for start, end in [(None, 10), (-1, 5), (10, 10), (10, 9), (0, 3600000001),
                           (False, 1200), (0.1, 200), ("0", 1000)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                self.case(live, start_ms=start, end_ms=end)
        self.assertEqual(self.db.catalog()["cases"], 0)

    def test_time_intersections_and_transcript_correction_refresh_quote(self):
        text = "[00:00] 开场\n[00:05.250] 这是问题\n[00:12] 回答\n[00:15] 结束"
        live = self.live(transcript=text)
        untimed = self.case(live, title="总体印象")
        answer = self.case(live, start_ms=12000)
        question = self.case(live, start_ms=5250, end_ms=12000)
        overlap = self.case(live, start_ms=11999, end_ms=12001)
        self.assertEqual(untimed["quote"], "")
        self.assertEqual(question["quote"], "这是问题")
        self.assertEqual(overlap["quote"], "这是问题\n回答")
        self.assertEqual(answer["quote"], "回答\n结束")
        self.assertEqual([r["id"] for r in self.db.source(live["id"])["cases"]],
                         [question["id"], overlap["id"], answer["id"], untimed["id"]])
        self.db.create_source({
            "revision": live["revision"], "transcript": text.replace("这是问题", "校正问题"),
        }, row_id=live["id"])
        self.assertEqual(self.db.case(question["id"])["quote"], "校正问题")
        self.assertEqual(self.ids("sources", q="这是问题"), [])
        self.assertEqual(self.ids("sources", q="校正问题"), [live["id"]])

    def test_suggestions_remain_drafts_until_saved(self):
        live = self.live(transcript="[00:00] 案例一：换工作\n[00:03] 问题：去哪里？\n[00:05] 建议：先实习")
        drafts = self.db.suggestions(live["id"])
        self.assertEqual(len(drafts), 1)
        self.assertEqual(self.db.catalog()["cases"], 0)
        saved = self.case(live, **drafts[0])
        self.assertEqual(saved["question"], "去哪里？")
        self.assertEqual(self.db.suggestions(live["id"]), [])
        video = self.live(kind="video")
        with self.assertRaises(ValueError):
            self.db.suggestions(video["id"])

    def test_duplicate_source_and_invalid_edits_roll_back(self):
        first = self.live(transcript="相同稿件")
        with self.assertRaises(Duplicate):
            self.live(title="同稿异名", transcript="  相同稿件  ")
        second = self.live(transcript="[00:00] 原有内容")
        for text, error in [(first["transcript"], Duplicate), (" ", ValueError),
                            ("[00:99] 不合法", ValueError)]:
            with self.subTest(text=text), self.assertRaises(error):
                self.db.create_source({
                    "revision": second["revision"], "title": "未保存", "transcript": text,
                }, row_id=second["id"])
            self.assertEqual(self.db.source(second["id"]), second)

    def test_case_identity_uses_source_title_and_start(self):
        one, two = self.live(), self.live()
        self.case(one)
        self.case(two)
        for start in (None, 0):
            if start is not None:
                self.case(one, start_ms=start)
            with self.assertRaises(Duplicate):
                self.case(one, start_ms=start, title=" 第一次投简历 ")
        another = self.case(one, start_ms=300)
        with self.assertRaises(Duplicate):
            self.db.create_case({"revision": another["revision"], "start_ms": 0},
                                row_id=another["id"])
        self.assertEqual(self.db.case(another["id"]), another)

    def test_chinese_substrings_exact_tags_and_combined_filters(self):
        one = self.live(transcript="开头" * 100 + "找工作的方法", tags=["实习", "求职"])
        two = self.live(kind="video", creator="李老师", tags=["求职", "实习生"])
        case = self.case(one, question="怎么选岗？", background="在读研究生",
                         advice="先了解行业", note="先试投", tags=["转行"])
        self.assertEqual(self.ids("sources", tag="实习"), [one["id"]])
        self.assertEqual(set(self.ids("sources", q="实习")), {one["id"], two["id"]})
        self.assertEqual(self.ids("sources", creator="小林", kind="live", tag="求职"), [one["id"]])
        self.assertEqual(self.ids("sources", creator="小林", kind="video"), [])
        hit = self.db.search("sources", {"q": "工作的方法"})
        self.assertIn("工作的方法", hit["items"][0]["preview"])
        for q in ("周末直播", "小林", "选岗", "研究生", "了解行", "试投", "转行"):
            with self.subTest(q=q):
                self.assertEqual(self.ids("cases", q=q, source_id=one["id"], tag="转行"),
                                 [case["id"]])
        self.assertEqual(self.ids("cases", source_id=two["id"]), [])
        self.assertEqual(self.ids("cases", tag="求职"), [])
        catalog = self.db.catalog()
        self.assertEqual(catalog["tags"]["sources"][0], {"name": "求职", "n": 2})
        self.assertEqual(catalog["tags"]["cases"], [{"name": "转行", "n": 1}])
        self.assertEqual([item["id"] for item in catalog["lives"]], [one["id"]])
        self.assertCountEqual(catalog["creators"], ["小林", "李老师"])

    def test_keyword_treats_punctuation_as_literal_and_ignores_json_syntax(self):
        live = self.live(tags=["ABC_10%"])
        self.case(live)
        self.assertEqual(self.ids("sources", q="abc_10%"), [live["id"]])
        for q in ("[", "]", '"', "abc_1%"):
            for table in ("sources", "cases"):
                with self.subTest(table=table, q=q):
                    self.assertEqual(self.ids(table, q=q), [])

    def test_sorting_and_pagination(self):
        a = self.live(title="C", date="2026-03-01")["id"]
        b = self.live(title="A", date="2026-03-01")["id"]
        c = self.live(title="B", date="2025-01-01")["id"]
        self.assertEqual(self.ids("sources"), [b, a, c])
        self.assertEqual(self.ids("sources", sort="new"), [c, b, a])
        self.assertEqual(self.ids("sources", sort="old"), [a, b, c])
        self.assertEqual(self.ids("sources", sort="title"), [b, c, a])
        page = self.db.search("sources", {"limit": "1", "offset": "1"})
        self.assertEqual(page["total"], 3)
        self.assertEqual([item["id"] for item in page["items"]], [a])
        self.assertEqual(self.ids("sources", offset=4), [])

    def test_concurrent_edits_and_stale_deletes(self):
        live = self.live()
        case = self.case(self.live(title="另一场直播"))
        for table, row, save, get in [
            ("sources", live, self.db.create_source, self.db.source),
            ("cases", case, self.db.create_case, self.db.case),
        ]:
            barrier = threading.Barrier(2)

            def edit(title):
                barrier.wait(timeout=5)
                try:
                    return save({"revision": row["revision"], "title": title}, row_id=row["id"])
                except Conflict:
                    return None

            with self.subTest(table=table), ThreadPoolExecutor(max_workers=2) as pool:
                winners = [r for r in pool.map(edit, ("第一次修改", "第二次修改")) if r]
                self.assertEqual(len(winners), 1)
                self.assertEqual(winners[0]["revision"], row["revision"] + 1)
                with self.assertRaises(Conflict):
                    self.db.delete(table, row["id"], row["revision"])
                self.assertEqual(get(row["id"]), winners[0])

    def test_revision_must_be_an_integer(self):
        live = self.live()
        for revision in (None, True, 1.0, "1"):
            with self.subTest(revision=revision), self.assertRaises(Conflict):
                self.db.create_source({"revision": revision, "note": "过期修改"}, row_id=live["id"])
        self.assertEqual(self.db.source(live["id"]), live)

    def test_media_reference_survives_edits_and_deleting_records_preserves_file(self):
        data = b"synthetic audio"
        name = store_media(io.BytesIO(data), len(data), ".mp3", self.db.media)
        with self.assertRaises(ValueError):
            self.db.create_source({"title": "非法引用"}, media="../" + name)
        live = self.db.create_source({"kind": "live", "title": "录音"}, media=name)
        with self.assertRaises(Duplicate):
            self.db.create_source({"title": "重复录音"}, media=name)
        updated = self.db.create_source({
            "revision": live["revision"], "transcript": "[00:00] 录音开头",
        }, row_id=live["id"])
        self.assertEqual(updated["media"], name)
        case = self.case(updated, start_ms=0)
        self.assertEqual(case["media"], name)
        self.assertEqual(case["quote"], "录音开头")
        self.db.delete("cases", case["id"], case["revision"])
        self.db.delete("sources", updated["id"], updated["revision"])
        self.assertEqual((self.db.media / name).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
