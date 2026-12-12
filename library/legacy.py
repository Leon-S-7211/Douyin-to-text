"""Read Douyin-to-Text transcripts without running the old app or changing its files."""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from datetime import date
from pathlib import Path

from .db import Duplicate, Library
from .text import read_document


# OBS used both "name_2026-04-27 10-47-31" and "2026-04-27 10-47-31".
_RECORDING = re.compile(
    r"(?:(?P<creator>.+?)_)?(?P<year>[0-9]{4})-?(?P<month>[0-9]{2})-?(?P<day>[0-9]{2})"
    r"(?:[ T_][0-9]{2}-?[0-9]{2}-?[0-9]{2})?(?:[ _](?P<title>.+))?"
)
_IGNORED = re.compile(
    r"^(?:[.~]|prompt(?:[_.-]|$)|requirements(?:[_.-]|$)|readme$|license$|changelog$)"
    r"|(?:^|[_ -])(?:金融分析|求职分析|分析报告|分析|analysis|report)(?:\s*\(\d+\))?$",
    re.IGNORECASE,
)


def metadata(stem: str) -> dict[str, str]:
    """Do not infer recording dates from copy/modify times."""
    item = {"title": stem, "creator": "", "date": ""}
    match = _RECORDING.fullmatch(stem)
    if match:
        try:
            recorded = date(*(int(match[k]) for k in ("year", "month", "day")))
        except ValueError:
            return item
        item["date"] = recorded.isoformat()
        item["creator"] = (match["creator"] or "").strip()
        item["title"] = (match["title"] or "").strip() or stem
    return item


def _folders(root: Path) -> list[Path]:
    if not root.is_dir():
        raise NotADirectoryError
    config = root / "config.json"
    paths = {}
    if config.is_file() and not config.is_symlink():
        try:
            settings = json.loads(config.read_text(encoding="utf-8-sig"))
            if isinstance(settings, dict) and isinstance(settings.get("paths"), dict):
                paths = settings["paths"]
        except (ValueError, OSError):
            print("无法读取配置，尝试默认的 transcripts 和 word 目录。")
    dirs = []
    for key, name in (("transcript_dir", "transcripts"), ("word_dir", "word")):
        value = paths.get(key)
        folder = root / name
        if isinstance(value, str) and value.strip():
            configured = root / value.strip()
            if configured.is_dir():
                folder = configured
            else:
                print(f"配置中的 {key} 不存在，尝试默认的 {name} 目录。")
        if folder.is_dir() and folder not in dirs:
            dirs.append(folder)
    # A project root contains prompts and settings. Never fall back to scanning
    # its own files if the configured output directories have disappeared.
    if not dirs:
        if config.exists() or (root / "run.py").exists():
            raise FileNotFoundError
        dirs.append(root)
    return dirs


def candidates(root: Path) -> list[list[Path]]:
    """Scan only direct children. Group TXT and its lossy Word export together."""
    groups: dict[str, list[Path]] = {}
    for folder in _folders(root):
        if folder.name.casefold() in {"文献", "分析报告", "analysis", "reports"}:
            continue
        for file in sorted(folder.iterdir()):
            if file.suffix.lower() not in {".txt", ".docx"} or _IGNORED.search(file.stem):
                continue
            if not file.is_symlink() and file.is_file():
                groups.setdefault(file.stem.casefold(), []).append(file)
    return [sorted(files, key=lambda p: p.suffix.lower() != ".txt")
            for _, files in sorted(groups.items())]


def transcript(path: Path) -> str:
    suffix = path.suffix.lower()
    with path.open("rb") as source:
        body = read_document(source.read(16 * 1024 * 1024 + 1), suffix).strip()
    if suffix == ".docx":
        lines = body.splitlines()
        for i, line in enumerate(lines[:3]):
            if "工具：Douyin-to-Text" in line and "转录日期：" in line:
                body = "\n".join(lines[i + 1:]).strip()
                break
    if not body:
        raise ValueError("没有正文")
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导入旧版 TXT 或 DOCX 转录稿，默认只预览。")
    parser.add_argument("old_root", type=Path, metavar="OLD_ROOT", help="旧项目根目录或转录稿目录")
    parser.add_argument("--apply", action="store_true", help="写入新库，按内容跳过重复项")
    parser.add_argument("--kind", choices=("video", "live"), default="video", help="本批类型，默认 video")
    parser.add_argument("--data", type=Path, metavar="DATA_DIR", help="新库数据目录",
                        default=os.environ.get("DY_LIBRARY_HOME", Path(__file__).resolve().parents[1] / "data"))
    args = parser.parse_args(argv)
    try:
        groups = candidates(args.old_root)
    except (OSError, ValueError):
        print("无法读取旧目录。请直接指定存放 TXT 或 DOCX 的目录。")
        return 2

    lib = None
    done = skipped = failures = 0
    mode = "导入" if args.apply else "预览"
    print(f"{mode}类型 {args.kind}，共 {len(groups)} 组转录稿。")
    for files in groups:
        for file in files:
            try:
                body = transcript(file)
                break
            except (ValueError, OSError):
                print(f"无法读取或正文为空  {file.name}")
        else:
            failures += 1
            continue
        item = metadata(file.stem)
        if args.apply:
            try:
                if lib is None:
                    lib = Library(args.data)
                lib.create_source({**item, "kind": args.kind, "transcript": body, "tags": ["旧版导入"]})
            except Duplicate:
                print(f"重复，已跳过  {file.name}")
                skipped += 1
                continue
            except ValueError:
                print(f"未通过入库校验  {file.name}")
                failures += 1
                continue
            except (OSError, sqlite3.Error):
                print("新库无法写入，请检查 --data 目录及权限。已导入的稿件可在重试时自动跳过。")
                return 2
        print(f"{mode}  {file.name}  {len(body)} 字")
        done += 1
    print(f"{mode} {done} 份，重复 {skipped} 份，失败 {failures} 份。")
    if not args.apply:
        print("未写入或查询新库。加 --apply 正式导入时才检查内容重复。")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
