import hashlib
import io
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from library import media


class MediaStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / "媒体"

    def test_streaming_hash_exact_size_and_short_reads(self):
        class ShortReads(io.BytesIO):
            def read(self, count):
                return super().read(min(count, 7919))

        data = b"sound" * 300000
        stream = ShortReads(data + b"trailer")
        name = media.store_media(stream, len(data), ".MP4", self.directory)
        self.assertEqual(name, hashlib.sha256(data).hexdigest() + ".mp4")
        self.assertEqual((self.directory / name).read_bytes(), data)
        self.assertEqual(stream.read(7), b"trailer")

    def test_simultaneous_duplicates_leave_single_copy_and_keep_source(self):
        source = self.root / "原录音.wav"
        source.write_bytes(b"audio")

        def store(_):
            with source.open("rb") as stream:
                return media.store_media(stream, 5, source.suffix, self.directory)

        with ThreadPoolExecutor(max_workers=4) as pool:
            names = list(pool.map(store, range(8)))
        self.assertEqual(set(names), {names[0]})
        self.assertEqual(list(self.directory.iterdir()), [self.directory / names[0]])
        self.assertEqual(source.read_bytes(), b"audio")
        self.assertEqual((self.directory / names[0]).read_bytes(), b"audio")

    def test_partial_and_interrupted_uploads_leave_no_files(self):
        interrupted = Mock()
        interrupted.read.side_effect = [b"abc", ConnectionResetError()]
        for stream in (io.BytesIO(b"abc"), interrupted):
            with self.assertRaises(ValueError):
                media.store_media(stream, 6, ".mp3", self.directory)
            self.assertEqual(list(self.directory.iterdir()), [])

    def test_rejects_invalid_metadata_before_reading(self):
        stream = Mock()
        for size in (0, -1, True, 1.1, 8 * 1024**3 + 1):
            with self.assertRaises(ValueError):
                media.store_media(stream, size, ".mp3", self.directory)
        for suffix in ("", "mov", ".exe", ".mp3/../x", ".mp4.txt"):
            with self.assertRaises(ValueError):
                media.store_media(stream, 10, suffix, self.directory)
        stream.read.assert_not_called()

    def test_existing_inconsistent_file_is_never_overwritten(self):
        self.directory.mkdir()
        target = self.directory / (hashlib.sha256(b"sample").hexdigest() + ".mov")
        target.write_bytes(b"preexisting")
        with self.assertRaises(ValueError):
            media.store_media(io.BytesIO(b"sample"), 6, ".mov", self.directory)
        self.assertEqual(target.read_bytes(), b"preexisting")
        self.assertEqual(list(self.directory.iterdir()), [target])


class ByteRangeTests(unittest.TestCase):
    def test_inclusive_boundaries(self):
        expected = {
            None: (0, 9), "bytes=0-0": (0, 0), "bytes=1-8": (1, 8),
            "bytes=9-": (9, 9), "bytes=-3": (7, 9), "bytes=-100": (0, 9),
            "Bytes=8-999": (8, 9), "bytes=00-01": (0, 1),
        }
        for header, bounds in expected.items():
            with self.subTest(header=header):
                self.assertEqual(media.byte_range(header, 10), bounds)

    def test_invalid_and_unsatisfiable(self):
        for header in ("", "items=1-3", "bytes=-0", "bytes=1-0", "bytes=10-",
                       "bytes=-", "bytes=0-1,4-5", "bytes=1", "bytes=--3", "bytes=+1-"):
            with self.subTest(header=header), self.assertRaises(ValueError):
                media.byte_range(header, 10)
        with self.assertRaises(ValueError):
            media.byte_range(None, 0)


class TranscriptionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "直播回放.mp4"
        self.source.write_bytes(b"mock")
        self.factory = Mock()
        self.engine = self.factory.return_value
        module = SimpleNamespace(WhisperModel=self.factory)
        modules = patch.dict(sys.modules, {"faster_whisper": module})
        modules.start()
        self.addCleanup(modules.stop)
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith("WHISPER_")})
        env.start()
        os.environ.pop("WHISPER_LANGUAGE", None)
        self.addCleanup(env.stop)
        media._load_model.cache_clear()
        self.addCleanup(media._load_model.cache_clear)

    def test_availability_does_not_load_model(self):
        with patch.object(media.importlib.util, "find_spec", side_effect=[None, object()]):
            self.assertFalse(media.available())
            self.assertTrue(media.available())
        self.factory.assert_not_called()

    def test_timestamps_progress_and_reuse(self):
        segments = [
            SimpleNamespace(start=0, end=0.201, text=" 你好 "),
            SimpleNamespace(start=0.21, end=0.3, text=" "),
            SimpleNamespace(start=0.305, end=1.002, text="回放"),
        ]
        self.engine.transcribe.side_effect = lambda *args, **kwargs: (
            iter(segments), SimpleNamespace(duration=1)
        )
        progress = []
        rows = media.transcribe(self.source, progress=progress.append)
        self.assertEqual(rows, [
            {"start_ms": 0, "end_ms": 201, "text": "你好"},
            {"start_ms": 305, "end_ms": 1002, "text": "回放"},
        ])
        self.assertEqual(progress, [0, 20, 99, 100])
        self.assertEqual(media.transcribe(self.source), rows)
        self.factory.assert_called_once_with("small", device="cpu", compute_type="int8",
                                             local_files_only=False)
        self.assertEqual(self.engine.transcribe.call_args.kwargs["language"], "zh")
        self.assertEqual(self.source.read_bytes(), b"mock")

    def test_offline_local_directory_and_language_detection(self):
        model = self.source.parent / "本地模型"
        model.mkdir()
        (model / "tokenizer.json").write_text("{}", encoding="utf-8")
        self.engine.transcribe.return_value = (
            [SimpleNamespace(start=1, end=2, text="word")], SimpleNamespace(duration=0)
        )
        with patch.dict(os.environ, WHISPER_MODEL=str(model), WHISPER_LANGUAGE="auto"):
            media.transcribe(self.source)
        self.assertTrue(self.factory.call_args.kwargs["local_files_only"])
        self.assertEqual(self.factory.call_args.args[0], str(model))
        self.assertIsNone(self.engine.transcribe.call_args.kwargs["language"])

    def test_no_download_when_local_directory_missing(self):
        with patch.dict(os.environ, WHISPER_MODEL=str(self.source.parent / "missing")):
            with self.assertRaisesRegex(RuntimeError, "找不到本地模型"):
                media.transcribe(self.source)
        self.factory.assert_not_called()

    def test_unavailable_dependency_and_load_failure(self):
        with patch.dict(sys.modules, {"faster_whisper": None}):
            with self.assertRaisesRegex(RuntimeError, "安装或修复"):
                media.transcribe(self.source)
        self.factory.side_effect = OSError("test")
        with patch.dict(os.environ, WHISPER_LOCAL_ONLY="1"):
            with self.assertRaisesRegex(RuntimeError, "缓存"):
                media.transcribe(self.source)
        self.assertTrue(self.factory.call_args.kwargs["local_files_only"])

    def test_transcription_failure_or_silence_never_marks_complete(self):
        def broken():
            yield SimpleNamespace(start=1, end=2, text="开场")
            raise OSError("test")

        progress = []
        self.engine.transcribe.return_value = (broken(), SimpleNamespace(duration=2))
        with self.assertRaisesRegex(RuntimeError, "音轨"):
            media.transcribe(self.source, progress=progress.append)
        self.engine.transcribe.return_value = ([], SimpleNamespace(duration=0))
        with self.assertRaisesRegex(ValueError, "人声"):
            media.transcribe(self.source, progress=progress.append)
        self.assertNotIn(100, progress)
        self.assertTrue(self.source.exists())


if __name__ == "__main__":
    unittest.main()
