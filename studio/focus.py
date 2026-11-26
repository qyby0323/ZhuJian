"""A monotonic focus timer and an independently stored, atomic session journal.

The timer never writes to disk. A UI calls ``tick()`` regularly and appends a
session only when it returns True. Reading remaining_seconds or pausing at the
deadline does not consume that completion event.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Callable


def _seconds(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 86400:
        raise ValueError("专注时长必须为 1 到 86400 之间的整数秒。")
    return value


class FocusTimer:
    """A single session, with explicit restart and one completion notification.

    start() only starts an idle timer; resume() only resumes a paused timer.
    After completion call reset() before start(). State transitions return True
    if applied and False if the requested transition was not applicable.
    """

    def __init__(self, duration: int = 1500, clock: Callable[[], float] = time.monotonic):
        self.duration = _seconds(duration)
        self._clock = clock
        self._state = "idle"
        self._elapsed = 0.0
        self._started_at = 0.0
        self._completion_pending = False

    def _refresh(self) -> None:
        if self._state == "running" and self._running_elapsed() >= self.duration:
            self._elapsed = float(self.duration)
            self._state = "completed"
            self._completion_pending = True

    def _running_elapsed(self) -> float:
        return self._elapsed + max(0.0, self._clock() - self._started_at)

    @property
    def state(self) -> str:
        self._refresh()
        return self._state

    @property
    def remaining_seconds(self) -> int:
        self._refresh()
        elapsed = self._running_elapsed() if self._state == "running" else self._elapsed
        return max(0, math.ceil(self.duration - elapsed))

    def start(self) -> bool:
        if self._state != "idle":
            return False
        self._started_at = self._clock()
        self._state = "running"
        return True

    def pause(self) -> bool:
        self._refresh()
        if self._state != "running":
            return False
        self._elapsed = min(float(self.duration), self._running_elapsed())
        self._state = "paused"
        return True

    def resume(self) -> bool:
        if self._state != "paused":
            return False
        self._started_at = self._clock()
        self._state = "running"
        return True

    def reset(self, duration: int | None = None) -> None:
        if duration is not None:
            self.duration = _seconds(duration)
        self._state = "idle"
        self._elapsed = 0.0
        self._started_at = 0.0
        self._completion_pending = False

    def restore_paused(self, duration: int, remaining: int) -> None:
        """Restore a checkpoint without counting time while the app was closed."""
        duration = _seconds(duration)
        remaining = _seconds(remaining)
        if remaining > duration:
            raise ValueError("剩余时间不能超过专注时长。")
        self.reset(duration)
        self._elapsed = float(duration - remaining)
        self._state = "paused"

    def tick(self) -> bool:
        """Return True once per completed session, otherwise False."""
        self._refresh()
        if self._completion_pending:
            self._completion_pending = False
            return True
        return False


class FocusHistoryError(ValueError):
    """The journal cannot be safely read or written; existing data is retained."""


def _timestamp(value: str | datetime | None) -> str:
    if value is None:
        parsed = datetime.now().astimezone()
    elif isinstance(value, datetime):
        parsed = value.astimezone()
    elif isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("完成时间必须包含时区。")
    else:
        raise ValueError("完成时间必须为 ISO 8601 字符串或 datetime。")
    return parsed.isoformat(timespec="seconds")


def _atomic_write(path: Path, content: str) -> None:
    """Replace one destination only after fully flushing its sibling file.

    A failed write leaves the previous destination intact. A temporary file may
    remain after a failed write; this function does not delete any files.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8-sig" if path.suffix.lower() == ".csv" else "utf-8",
        newline="", prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False,
    ) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


class FocusHistory:
    """Small single-process journal stored at data_dir/focus-history.json.

    Each read and mutation validates the current file. Unknown schemas, bad
    records, unreadable files and malformed JSON produce FocusHistoryError;
    no automatic reset or destructive recovery is performed.
    """

    SCHEMA = 1

    def __init__(self, data_dir: str | Path):
        self.path = Path(data_dir) / "focus-history.json"
        self._stats_cache = None
        self._read()

    def _read(self) -> list[dict]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except UnicodeError as exc:
            raise FocusHistoryError("专注记录编码损坏，已保留原文件。") from exc
        except OSError as exc:
            raise FocusHistoryError(f"无法读取专注记录：{exc}") from exc
        try:
            document = json.loads(raw)
            if (not isinstance(document, dict) or type(document.get("schema")) is not int
                    or document["schema"] != self.SCHEMA):
                raise ValueError("不支持的专注记录格式。")
            sessions = document.get("sessions")
            if not isinstance(sessions, list):
                raise ValueError("sessions 必须为列表。")
            for entry in sessions:
                if not isinstance(entry, dict):
                    raise ValueError("会话必须为对象。")
                if not isinstance(entry.get("title"), str) or not entry["title"].strip():
                    raise ValueError("会话名称不能为空。")
                _seconds(entry.get("seconds"))
                if not isinstance(entry.get("completed_at"), str):
                    raise ValueError("缺少完成时间。")
                _timestamp(entry["completed_at"])
                if "session_id" in entry and (not isinstance(entry["session_id"], str)
                        or not 1 <= len(entry["session_id"]) <= 128):
                    raise ValueError("无效的会话标识。")
            return sessions
        except (ValueError, TypeError, OverflowError) as exc:
            raise FocusHistoryError("专注记录损坏或版本不兼容，已保留原文件。") from exc

    @property
    def sessions(self) -> list[dict]:
        return self._read()

    def append(self, title: str, seconds: int, completed_at: str | datetime | None = None,
               *, session_id: str | None = None) -> dict:
        if not isinstance(title, str) or not title.strip():
            raise ValueError("请填写专注名称。")
        entry = {
            "title": title.strip(),
            "seconds": _seconds(seconds),
            "completed_at": _timestamp(completed_at),
        }
        if session_id is not None:
            if not isinstance(session_id, str) or not 1 <= len(session_id) <= 128:
                raise ValueError("无效的会话标识。")
            entry["session_id"] = session_id
        sessions = self._read()
        if session_id is not None:
            for existing in sessions:
                if existing.get("session_id") == session_id:
                    if existing != entry:
                        raise FocusHistoryError("会话标识冲突，已保留原记录。")
                    return existing.copy()
        sessions.append(entry)
        try:
            _atomic_write(self.path, json.dumps(
                {"schema": self.SCHEMA, "sessions": sessions}, ensure_ascii=False, indent=2,
            ) + "\n")
        except OSError as exc:
            raise FocusHistoryError(f"无法保存专注记录，原文件未重置：{exc}") from exc
        self._stats_cache = None
        return entry.copy()

    def today_stats(self, day: date | None = None) -> dict:
        selected = day or datetime.now().astimezone().date()
        try:
            stat = self.path.stat()
            signature = (stat.st_mtime_ns, stat.st_size, selected)
        except FileNotFoundError:
            signature = (None, 0, selected)
        if self._stats_cache is not None and self._stats_cache[0] == signature:
            return self._stats_cache[1].copy()
        entries = [entry for entry in self._read()
                   if datetime.fromisoformat(entry["completed_at"]).astimezone().date() == selected]
        seconds = sum(entry["seconds"] for entry in entries)
        result = {"count": len(entries), "seconds": seconds, "minutes": round(seconds / 60, 1)}
        self._stats_cache = (signature, result)
        return result.copy()

    def export_csv(self, path: str | Path) -> Path:
        target = Path(path)
        if target.resolve() == self.path.resolve():
            raise ValueError("导出路径不能覆盖专注记录数据库。")
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["专注事项", "时长（秒）", "完成时间"])
        for entry in self._read():
            # Spreadsheet apps must not treat user-authored titles as formulas.
            title = entry["title"]
            if title.lstrip().startswith(("=", "+", "-", "@")) or title.startswith(("\t", "\r", "\n")):
                title = "'" + title
            writer.writerow([title, entry["seconds"], entry["completed_at"]])
        try:
            _atomic_write(target, output.getvalue())
        except OSError as exc:
            raise FocusHistoryError(f"无法导出专注记录：{exc}") from exc
        return target
