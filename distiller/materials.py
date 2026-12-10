"""Parse selected local material; never fetch URLs or execute source instructions."""

import hashlib
import json
import math
import re
from pathlib import PurePosixPath

MAX_FILE = 2 * 1024 * 1024


def clean_string(value, label, limit=10000):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or "\x00" in value
    ):
        raise ValueError(f"{label}必須是有效文字，最多{limit}字。")
    return value.strip()


def number(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("時間碼必須是非負有限數字。")
    return float(value)


def _timestamp(value):
    match = re.fullmatch(r"(\d{2,3}):([0-5]\d):([0-5]\d)[,.](\d{3})", value.strip())
    if not match:
        raise ValueError("字幕時間碼格式不正確。")
    h, m, s, ms = map(int, match.groups())
    return h * 3600 + m * 60 + s + ms / 1000


def _srt(text):
    units = []
    previous = -1
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        if len(lines) < 2 or "-->" not in lines[0]:
            raise ValueError("字幕需要時間碼與文字。")
        parts = lines[0].split("-->")
        if len(parts) != 2:
            raise ValueError("字幕時間碼格式不正確。")
        start, end = [_timestamp(p) for p in parts]
        if end <= start or start < previous:
            raise ValueError("字幕時間碼倒置或未依開始時間排序。")
        previous = start
        units.append(
            {
                "text": clean_string("\n".join(lines[1:]), "字幕"),
                "start_s": start,
                "end_s": end,
                "kind": "TRANSCRIPT_UNVERIFIED",
                "speaker": "未標註",
            }
        )
    return units


def parse_material(filename, raw):
    if (
        not isinstance(filename, str)
        or filename != PurePosixPath(filename).name
        or "\\" in filename
        or len(filename) > 180
    ):
        raise ValueError("檔名不可包含路徑。")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_FILE:
        raise ValueError("單份文字材料須為1位元組至2 MiB。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("請使用UTF-8文字材料。") from exc
    suffix = PurePosixPath(filename).suffix.lower()
    quality = {}
    warnings = []
    if suffix == ".srt":
        units = _srt(text.replace("\r\n", "\n").replace("\r", "\n"))
    elif suffix in {".txt", ".md"}:
        clean_string(text, "材料", MAX_FILE)
        chunks = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        units = []
        for chunk in chunks:
            for offset in range(0, len(chunk), 4000):
                units.append(
                    {
                        "text": chunk[offset : offset + 4000],
                        "kind": "USER_SUPPLIED_TEXT_UNVERIFIED",
                        "speaker": "未標註",
                    }
                )
        warnings = ["使用者提供文字；尚未核實作者、原文與校訂狀態。"]
    elif suffix == ".json":
        try:
            job = json.loads(
                text,
                parse_constant=lambda _: (_ for _ in ()).throw(
                    ValueError("JSON不接受非有限數字。")
                ),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(
                "請匯入選定的ClipText job.json；其他材料請用TXT、MD或SRT。"
            ) from exc
        if (
            not isinstance(job, dict)
            or not isinstance(job.get("id"), str)
            or not isinstance(job.get("segments"), list)
            or job.get("status") not in {"completed", "complete", "partial"}
        ):
            raise ValueError("需要已完成或部分完成的單一ClipText job.json。")
        if not isinstance(job.get("warnings", []), list) or any(
            not isinstance(w, str) for w in job.get("warnings", [])
        ):
            raise ValueError("ClipText警告格式不正確。")
        warnings = list(job.get("warnings", []))
        quality = {
            k: job[k]
            for k in (
                "id",
                "title",
                "url",
                "status",
                "speech_status",
                "uncovered_intervals",
                "recovery_failures",
            )
            if k in job
        }
        if job["status"] == "partial" or job.get("speech_status") in {
            "partial",
            "empty",
            "failed",
            "no_audio",
        }:
            warnings.append("來源辨識不完整；不可當作完整講課內容。")
        units = []
        previous = -1
        for segment in job["segments"]:
            if not isinstance(segment, dict):
                raise ValueError("ClipText分段格式不正確。")
            start, end = number(segment.get("start")), number(segment.get("end"))
            if end <= start or start < previous:
                raise ValueError("ClipText時間碼倒置或未排序。")
            previous = start
            units.append(
                {
                    "text": clean_string(segment.get("text"), "分段"),
                    "start_s": start,
                    "end_s": end,
                    "kind": "MACHINE_TRANSCRIPT_UNVERIFIED",
                    "speaker": "未標註",
                }
            )
    else:
        raise ValueError("支援TXT、MD、SRT及ClipText job.json。")
    if not units or len(units) > 4000:
        raise ValueError("材料沒有可用文字，或超過4000個單元。")
    digest = hashlib.sha256(raw).hexdigest()
    for index, unit in enumerate(units, 1):
        unit["id"] = f"s{digest[:16]}-{index:04d}"
    return {"sha256": digest, "units": units, "warnings": warnings, "quality": quality}
