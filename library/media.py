"""本地媒体导入、按字节播放和按需启用的离线语音识别。"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Callable


MEDIA_SUFFIXES = {
    ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".flv", ".ts",
    ".m2ts", ".mpeg", ".mpg", ".wmv", ".3gp", ".mp3", ".m4a", ".aac",
    ".wav", ".flac", ".ogg", ".oga", ".opus", ".wma", ".amr",
}
MAX_MEDIA_BYTES = 8 * 1024**3
_CHUNK_SIZE = 1024**2
_transcription_lock = threading.Lock()


def store_media(stream: BinaryIO, size: int, suffix: str, directory: Path) -> str:
    """只读入本次请求声明的字节，写完后才发布文件，保留来源和已有副本。"""
    if type(size) is not int or not 0 < size <= MAX_MEDIA_BYTES:
        raise ValueError("媒体文件不能为空，单个文件最大 8 GiB。")
    if not isinstance(suffix, str) or suffix.lower() not in MEDIA_SUFFIXES:
        raise ValueError("不支持这种媒体格式，请选择常见的音频或视频文件。")

    digest = hashlib.sha256()
    remaining = size
    temp = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as out:
                temp = Path(out.name)
                while remaining:
                    limit = min(remaining, _CHUNK_SIZE)
                    data = stream.read(limit)
                    if not data or len(data) > limit:
                        raise ValueError("收到的媒体文件大小不符，请重新导入。")
                    out.write(data)
                    digest.update(data)
                    remaining -= len(data)
                out.flush()
                os.fsync(out.fileno())

            target = directory / (digest.hexdigest() + suffix.lower())
            # Windows 的 rename 不覆盖目标，POSIX 用硬链接实现同样的原子语义。
            try:
                if os.name == "nt":
                    temp.rename(target)
                    temp = None
                else:
                    os.link(temp, target)
            except FileExistsError:
                if target.is_symlink() or not target.is_file() or target.stat().st_size != size:
                    raise ValueError("已有同名文件异常，请检查媒体目录。")
            return target.name
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("导入中断，请检查连接、磁盘空间和媒体目录的写入权限。") from exc


def byte_range(header: str | None, size: int) -> tuple[int, int]:
    """解析单个 HTTP Range，返回含首尾字节的区间，无效或不满足时抛出 ValueError。"""
    if type(size) is not int or size <= 0:
        raise ValueError("媒体文件为空或大小异常。")
    if header is None:
        return 0, size - 1
    match = (
        re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", header.strip(), re.IGNORECASE)
        if isinstance(header, str) else None
    )
    if not match or not any(match.groups()):
        raise ValueError("仅支持一个有效的字节范围。")
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start, end = max(0, size - int(last)), size - 1
    if start > end:
        raise ValueError("请求的字节超出媒体范围。")
    return start, end


def available() -> bool:
    """仅检测可选依赖，打开资料库不会加载模型或触发下载。"""
    return importlib.util.find_spec("faster_whisper") is not None


@lru_cache(maxsize=1)
def _load_model(name: str, device: str, compute: str, local_only: bool):
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        raise RuntimeError("无法启用本地转录，请安装或修复 faster-whisper 后再试。") from exc

    path = Path(name).expanduser()
    if path.is_dir():
        if not (path / "tokenizer.json").is_file():
            raise RuntimeError("本地模型缺少 tokenizer.json，请检查 WHISPER_MODEL 目录。")
        name, local_only = str(path), True
    elif path.is_absolute() or name.startswith(".") or "\\" in name:
        raise RuntimeError("找不到本地模型，请检查 WHISPER_MODEL 指定的目录。")
    try:
        return WhisperModel(name, device=device, compute_type=compute, local_files_only=local_only)
    except Exception as exc:
        hint = "请检查模型目录或本地缓存。" if local_only else "首次使用需联网下载模型，也可设置 WHISPER_MODEL 指向本地模型目录。"
        raise RuntimeError(f"无法加载转录模型。{hint}") from exc


def transcribe(path: Path, *, progress: Callable[[int], None] | None = None) -> list[dict]:
    """使用 faster-whisper 内置的 PyAV 解码。串行复用模型以控制多任务内存。"""
    if not path.is_file():
        raise ValueError("找不到媒体文件，请重新导入。")
    if progress:
        progress(0)
    with _transcription_lock:
        model = _load_model(
            os.getenv("WHISPER_MODEL", "").strip() or "small",
            os.getenv("WHISPER_DEVICE", "").strip() or "cpu",
            os.getenv("WHISPER_COMPUTE_TYPE", "").strip() or "int8",
            os.getenv("WHISPER_LOCAL_ONLY", "").strip().lower() in {"1", "yes", "true", "on"},
        )
        language = os.getenv("WHISPER_LANGUAGE", "zh").strip().lower()
        rows = []
        previous = 0
        try:
            segments, info = model.transcribe(
                str(path), language=None if language in {"", "auto"} else language,
                vad_filter=True, condition_on_previous_text=False,
            )
            duration = info.duration or 0
            for segment in segments:
                text = segment.text.strip()
                if not text:
                    continue
                start = max(0, round(segment.start * 1000))
                end = max(start + 1, round(segment.end * 1000))
                rows.append({"start_ms": start, "end_ms": end, "text": text})
                if progress and duration > 0:
                    percent = min(99, int(100 * segment.end / duration))
                    if percent > previous:
                        progress(percent)
                        previous = percent
        except Exception as exc:
            raise RuntimeError("转录失败，请检查音轨能否播放，或导入已有字幕。") from exc

    if not rows:
        raise ValueError("未识别到清晰的人声，请检查音轨或导入已有字幕。")
    if progress:
        progress(100)
    return rows
