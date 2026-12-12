"""Import transcripts and propose reviewable case boundaries, entirely offline."""
from __future__ import annotations

import html
import io
import re
import zipfile
import zlib
from xml.parsers import expat


_MAX_BYTES = 16 * 1024 * 1024


def _word_text(data: bytes) -> str:
    # Read only the main story. Never unpack attachments, follow links or load a DTD.
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [i for i in archive.infolist() if i.filename == "word/document.xml"]
            if len(entries) != 1:
                raise ValueError("Word 文档缺少唯一的正文，请另存为 DOCX 后重试。")
            entry = entries[0]
            if entry.file_size > _MAX_BYTES:
                raise ValueError("Word 正文解压后超过 16 MB，请分开导入。")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("不支持这种 Word 压缩格式，请另存为 DOCX。")
            with archive.open(entry) as stream:
                body = stream.read(_MAX_BYTES + 1)
        if len(body) > _MAX_BYTES:
            raise ValueError("Word 正文解压后超过 16 MB，请分开导入。")

        output = io.StringIO()
        in_text = False

        def begin(tag, attrs):
            nonlocal in_text
            name = tag.split("}")[-1]
            if name == "t":
                in_text = True
            elif name in ("br", "cr", "tab"):
                output.write("\t" if name == "tab" else "\n")

        def end(tag):
            nonlocal in_text
            name = tag.split("}")[-1]
            if name == "t":
                in_text = False
            elif name == "p":
                output.write("\n")

        def reject_dtd(*args):
            raise ValueError("Word 正文包含不支持的 DTD 声明，请另存为纯文本。")

        parser = expat.ParserCreate(namespace_separator="}")
        parser.StartDoctypeDeclHandler = reject_dtd
        parser.StartElementHandler = begin
        parser.EndElementHandler = end
        parser.CharacterDataHandler = lambda s: output.write(s) if in_text else None
        parser.Parse(body, True)
        return output.getvalue().strip()
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, zlib.error,
            expat.ExpatError, LookupError, UnicodeError) as exc:
        raise ValueError("无法读取 Word 正文，请检查文件是否损坏或加密。") from exc


def read_document(data: bytes, suffix: str) -> str:
    """Read an uploaded transcript. Old Windows text files can use GB18030."""
    ext = suffix.lower().rsplit(".", 1)[-1]
    if len(data) > _MAX_BYTES:
        raise ValueError("文件超过 16 MB，请分开导入。")
    if ext == "docx":
        return _word_text(data)
    if ext not in {"txt", "md", "srt", "vtt"}:
        raise ValueError("请选择 TXT、MD、SRT、VTT 或 DOCX 文件。")
    encodings = ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeError:
            continue
        if "\x00" not in text:
            return text
    raise ValueError("无法识别文字编码，请另存为 UTF-8 文本。")


def format_time(ms: int) -> str:
    """Format elapsed time, keeping subtitle precision when present."""
    if ms is None:
        return ""
    if not isinstance(ms, int) or ms < 0:
        raise ValueError("时间应为非负整数毫秒。")
    minutes, rem = divmod(ms, 60_000)
    hours, minutes = divmod(minutes, 60)
    seconds, fraction = divmod(rem, 1000)
    prefix = f"{hours:02d}:" if hours else ""
    tail = f".{fraction:03d}" if fraction else ""
    return f"{prefix}{minutes:02d}:{seconds:02d}{tail}"


_CLOCK = r"[0-9]+[:：][0-9]+(?:[:：][0-9]+)?(?:[.,][0-9]+)?"
_TIME = re.compile(rf"(?P<start>{_CLOCK})(?:\s*(?:--?>|→|至|[-–—~～])\s*(?P<end>{_CLOCK}))?")
_LOOKS_TIMED = re.compile(r"^[\[【（(]?\s*[-−]?[0-9]+[:：][0-9]")
_BRACKETS = {"[": "]", "【": "】", "(": ")", "（": "）"}
_SETTINGS = re.compile(r"^(?:(?:line|position|size|align|vertical|region):\S+\s*)+")
_SUB_TAG = re.compile(rf"</?(?:[ibu]|ruby|rt|v|lang|c)(?:[.\s][^>]*)?>|<{_CLOCK}>", re.I)


def _clock_ms(raw: str, line_no: int) -> int:
    main, _, fraction = raw.replace(",", ".").partition(".")
    parts = main.replace("：", ":").split(":")
    if (len(parts[0]) > 6 or len(fraction) > 3
            or any(len(s) != 2 or int(s) >= 60 for s in parts[1:])):
        raise ValueError(f"第 {line_no} 行时间无效，请用 分:秒 或 时:分:秒，秒数应在 00–59 之间。")
    seconds = 0
    for n in parts:
        seconds = seconds * 60 + int(n)
    ms = seconds * 1000 + int(fraction.ljust(3, "0"))
    if ms > 3_600_000_000:
        raise ValueError(f"第 {line_no} 行时间超过 1000 小时，请检查时间戳。")
    return ms


def _prefix(line: str, line_no: int):
    if not _LOOKS_TIMED.match(line):
        if re.match(r"^[\[【（(]\s*\d+[:：]", line) or re.match(r"^(?:[\d:.,]+\s*-->|.*?-->\s*\d+:)", line):
            raise ValueError(f"第 {line_no} 行时间格式无效，请检查时间戳。")
        return None
    closing = _BRACKETS.get(line[0])
    value = line[1:].lstrip() if closing else line
    match = _TIME.match(value)
    if not match:
        raise ValueError(f"第 {line_no} 行时间格式无效。")
    start = _clock_ms(match["start"], line_no)
    end = _clock_ms(match["end"], line_no) if match["end"] else None
    if end is not None and end < start:
        raise ValueError(f"第 {line_no} 行的结束时间早于开始时间。")
    rest = value[match.end():].lstrip()
    if closing:
        if not rest.startswith(closing):
            raise ValueError(f"第 {line_no} 行时间戳不完整，请检查括号与结束时间。")
        rest = rest[1:].lstrip()
    if re.match(r"^(?:--?>|→|[:：.,]\d)", rest):
        raise ValueError(f"第 {line_no} 行时间格式无效，请检查结束时间。")
    if "-->" in value[:match.end()]:
        rest = _SETTINGS.sub("", rest)
    return start, end, rest.lstrip(":： \t")


def _subtitle_text(line: str) -> str:
    line = re.sub(r"<v(?:\.[^ >]+)*\s+([^>]+)>", r"\1：", line, flags=re.I)
    return html.unescape(_SUB_TAG.sub("", line)).strip()


def parse_transcript(text: str) -> list[dict]:
    """Read the legacy TXT format, simple line timestamps, plain text, SRT or WebVTT."""
    lines = text.lstrip("\ufeff").splitlines()
    vtt = bool(re.match(r"^WEBVTT(?:\s|$)", text.lstrip("\ufeff \n\r\t")))
    result = []
    cue = None
    metadata = False
    subtitle = False
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            cue = None
            metadata = False
            continue
        if vtt and re.match(r"^(?:WEBVTT|NOTE|STYLE|REGION)(?:\s|$)", line):
            metadata = True
        if metadata and "-->" not in line:
            continue
        metadata = False
        # SRT numeric indexes and WebVTT cue IDs precede a time range.
        if i + 1 < len(lines) and "-->" in lines[i + 1] and "-->" not in line:
            if line.isdecimal() or (vtt and cue is None):
                continue
        # A subtitle's spoken text can itself start with a time, e.g. "12:30 集合".
        timing = None if cue is not None and subtitle and "-->" not in line else _prefix(line, i + 1)
        if timing:
            start, end, line = timing
            subtitle = "-->" in raw
            cue = {"start_ms": start, "end_ms": end, "text": []}
            result.append(cue)
        if cue is None:
            result.append({"start_ms": None, "end_ms": None, "text": line})
        else:
            content = _subtitle_text(line) if subtitle else line
            if content:
                cue["text"].append(content)

    result = [s for s in result if s["text"]]
    for i, current in enumerate(result):
        if current["start_ms"] is None:
            continue
        current["text"] = "\n".join(current["text"])
        if current["end_ms"] is None and i + 1 < len(result):
            nxt = result[i + 1]["start_ms"]
            if nxt is not None and nxt > current["start_ms"]:
                current["end_ms"] = nxt
    return result


def excerpt(segments: list[dict], start_ms: int | None, end_ms: int | None) -> str:
    """Return original lines overlapping [start, end), including legacy point cues."""
    if start_ms is not None and end_ms is not None and end_ms < start_ms:
        raise ValueError("结束时间不能早于开始时间。")
    if start_ms is not None and start_ms == end_ms:
        return ""
    output = []
    for segment in segments:
        start, end = segment["start_ms"], segment["end_ms"]
        if start_ms is None and end_ms is None:
            output.append(segment["text"])
        elif start is not None and (end_ms is None or start < end_ms):
            if start_ms is None or start >= start_ms or (end is not None and end > start_ms):
                output.append(segment["text"])
    return "\n".join(output)


# Explicit boundaries only. A question mark on its own cannot start a case.
_NUM = r"[零〇一二三四五六七八九十百两\d]+"
_CALLER = r"连麦(?:者|人|嘉宾|的同学|的朋友|的观众)?"
_MARKER = re.compile(
    rf"^(?:(?:案例|连麦案例|{_CALLER})\s*(?:[#第]\s*)?{_NUM}(?:位|号)?"
    rf"|第\s*{_NUM}\s*(?:位|个|场|段|次)?(?:{_CALLER}|案例|同学|朋友|观众|来电)"
    rf"|第\s*{_NUM}\s*位"
    r"|案例|连麦)(?=$|[\s:：、，,.。|｜\-—】\]])"
)
_SWITCH = re.compile(
    r"^(?:(?:好[的了]?|好嘞|来|那|下面|接下来|我们|咱们|现在|麻烦|继续|有请|请|欢迎|接通|接入|接|连线|连麦|连|换)[，,。！! \t]*){0,6}"
    rf"(?:下一位(?:{_CALLER}|同学|朋友|观众|嘉宾|网友|老师|小伙伴)?|下一个(?:连麦|案例|同学))"
    r"(?=$|你好|您好|请说|[\s:：、，,。!！?？\-—】\]])"
)
_STOP = re.compile(r"^(?:本次|本场|本段|本轮)?(?:连麦|案例|直播)(?:已)?结束(?:$|[，,。！! ])")
_FIELD = re.compile(
    r"^[【\[]?(?:(?P<background>背景|个人背景|基本情况|个人情况|情况)"
    r"|(?P<question>问|问题|提问|咨询问题|诉求|核心问题)"
    r"|(?P<advice>答|解答|回答|建议|主播建议|老师建议|解决方案))"
    r"(?:[】\]]\s*[:：]?|\s*[:：])\s*(?P<value>.+)"
)


def suggest_cases(segments: list[dict]) -> list[dict]:
    """Split only at recognizable transitions. Unclear fields are left for human review."""
    cases = []
    current = None
    fields = {}

    def finish(next_start=None):
        if current is None or not any(fields.values()):
            return
        for name, values in fields.items():
            current[name] = "\n".join(values)
        start, end = current["start_ms"], current["end_ms"]
        if start is None:
            current["end_ms"] = None
        elif end is None or end <= start:
            current["end_ms"] = None
            if next_start is not None and next_start > start:
                current["end_ms"] = next_start
        title = current["title"] or current["question"] or current["background"] or current["marker"]
        current["title"] = title.splitlines()[0][:60]
        del current["marker"]
        cases.append(current)

    for segment in segments:
        for raw in segment["text"].splitlines():
            line = raw.strip().strip("*# ").strip()
            line = re.sub(r"^(?:主播|主持人|老师)\s*[:：]\s*", "", line)
            if not line:
                continue
            if _STOP.match(line):
                finish(segment["start_ms"])
                current = None
                continue
            header = line.lstrip("【[")
            marker = _MARKER.match(header) or _SWITCH.match(header)
            if marker:
                finish(segment["start_ms"])
                line = header[marker.end():].strip(" \t:：、，,.。!！|｜-—】]")
                if re.fullmatch(r"(?:你|您)好(?:[，, ]*请说)?|请说", line):
                    line = ""
                current = {"title": "", "marker": marker[0],
                           "start_ms": segment["start_ms"], "end_ms": segment["end_ms"]}
                fields = {"question": [], "background": [], "advice": []}
            if current is None:
                continue
            current["end_ms"] = segment["end_ms"]
            if not line:
                continue
            field = _FIELD.match(line)
            if field:
                name = next(k for k in fields if field[k])
                fields[name].append(field["value"].strip())
            elif line.endswith(("?", "？")):
                fields["question"].append(line)
            elif line.startswith(("我建议", "我的建议是", "建议你", "建议先")):
                fields["advice"].append(line)
            else:
                if marker:
                    current["title"] = line
                fields["background"].append(line)
    finish()
    return cases
