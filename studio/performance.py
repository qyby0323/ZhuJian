"""Editable, offline-first frame-time analysis and bounded PresentMon capture.

CSV semantics: PresentMon's MsBetweenPresents is the interval between Present
calls (not a promise of displayed FPS). CPUFrameTime is accepted for v2 logs.
See https://github.com/GameTechDev/PresentMon/blob/main/README-ConsoleApplication.md
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
import io
import json
import math
from pathlib import Path
import subprocess
import threading
import time
from uuid import uuid4

from studio.focus import _atomic_write


class PerformanceError(ValueError):
    pass


@dataclass
class FrameSeries:
    application: str
    process_id: str
    swap_chain: str
    metric: str
    intervals: list[float] = field(default_factory=list)
    rejected: int = 0

    @property
    def label(self):
        return f'{self.application} · PID {self.process_id} · {self.swap_chain}'

    def statistics(self):
        if not self.intervals:
            raise PerformanceError('这一组没有有效帧间隔。')
        values = sorted(self.intervals)
        count = len(values)
        total = math.fsum(values)
        worst_count = max(1, math.ceil(count * .01))
        slowest_mean = math.fsum(values[-worst_count:]) / worst_count
        return {
            'frames': count,
            'average_fps': 1000 * count / total,
            'one_percent_low_fps': 1000 / slowest_mean,
            'mean_frame_ms': total / count,
            'p99_frame_ms': values[max(0, math.ceil(count * .99) - 1)],
            'max_frame_ms': values[-1],
            'summed_intervals_seconds': total / 1000,
            'rejected_rows': self.rejected,
        }


@dataclass
class FrameReport:
    source: Path
    metric: str
    series: list[FrameSeries]
    rows: int
    rejected: int


def read_csv(path, *, max_bytes=64 * 1024 * 1024, max_rows=500_000):
    """Read one bounded local CSV. Never merge different swap chains or PIDs."""
    source = Path(path)
    try:
        if source.stat().st_size > max_bytes:
            raise PerformanceError('CSV 超过 64 MB，请缩短采样或拆分文件。')
        with source.open('rb') as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as exc:
        raise PerformanceError(f'无法读取采样文件：{exc}') from exc
    if len(raw) > max_bytes:
        raise PerformanceError('CSV 大小超过读取限制。')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = raw.decode('utf-16') if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else raw.decode('gb18030')
        except UnicodeError as exc:
            raise PerformanceError('CSV 编码无法识别，请使用 UTF-8 导出。') from exc
    groups = {}
    rows = rejected = 0
    try:
        reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        original = reader.fieldnames or []
        headers = {name.strip().casefold(): name for name in original if name}
        if len(headers) != len(original) or '' in headers:
            raise PerformanceError('CSV 表头包含空值或重复字段。')
        candidates = ('msbetweenpresents', 'cpuframetime', 'frame_time_ms')
        metric_key = next((name for name in candidates if name in headers), None)
        if metric_key is None:
            raise PerformanceError('缺少帧间隔列：需要 MsBetweenPresents、CPUFrameTime 或 frame_time_ms。')
        metric = headers[metric_key]
        def value(row, key, fallback):
            content = row.get(headers.get(key, ''), fallback)
            return str(content or fallback).strip()
        for row in reader:
            rows += 1
            if rows > max_rows:
                raise PerformanceError('CSV 超过 500000 行，请拆分后导入。')
            application = value(row, 'application', '未标注应用')
            pid = value(row, 'processid', '—')
            chain = value(row, 'swapchainaddress', '默认交换链')
            key = (application, pid, chain)
            if key not in groups:
                if len(groups) >= 1000:
                    raise PerformanceError('采样组超过 1000 个，请仅保留目标进程。')
                groups[key] = FrameSeries(*key, metric)
            group = groups[key]
            try:
                if None in row:
                    raise ValueError('extra columns')
                interval = float(row.get(metric, ''))
                if (not math.isfinite(interval) or not 0 < interval <= 600_000
                        or not math.isfinite(1000 / interval)):
                    raise ValueError('invalid interval')
            except (TypeError, ValueError, OverflowError):
                group.rejected += 1
                rejected += 1
                continue
            group.intervals.append(interval)
    except csv.Error as exc:
        raise PerformanceError(f'CSV 格式无效：{exc}') from exc
    series = sorted((group for group in groups.values() if group.intervals),
                    key=lambda group: len(group.intervals), reverse=True)
    if not series:
        raise PerformanceError('未发现有效帧间隔。目标程序可能未呈现画面，或采样尚未结束。')
    return FrameReport(source.resolve(), metric, series, rows, rejected)


def export_report(report, target):
    target = Path(target)
    if target.resolve() == report.source.resolve():
        raise PerformanceError('报告不能覆盖原始采样 CSV。')
    payload = {
        'schema': 1, 'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'source': str(report.source), 'metric': report.metric,
        'definitions': {
            'average_fps': '1000 / mean(frame interval ms)',
            'one_percent_low_fps': '1000 / mean(slowest ceil(N * 0.01) frame intervals)',
            'p99_frame_ms': 'nearest-rank 99th percentile',
            'scope': 'Present-call or CPU intervals; not measured displayed FPS or input latency',
        },
        'rows': report.rows, 'rejected_rows': report.rejected,
        'groups': [{'application': group.application, 'process_id': group.process_id,
                    'swap_chain': group.swap_chain, **group.statistics()} for group in report.series],
    }
    _atomic_write(target, json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    return target


def list_processes():
    """Local process names only; no command lines, titles or window contents."""
    result = subprocess.run(['tasklist.exe', '/FO', 'CSV', '/NH'], capture_output=True,
                            timeout=5, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise PerformanceError('无法列出进程，可直接填写目标进程 PID。')
    decoded = result.stdout.decode('mbcs', errors='replace')
    return sorted([(row[0], int(row[1])) for row in csv.reader(io.StringIO(decoded))
                   if len(row) >= 2 and row[1].isdigit() and int(row[1]) > 0],
                  key=lambda pair: (pair[0].casefold(), pair[1]))


class CaptureJob:
    """One owned ETW session. No elevation, injection or stopping other sessions."""
    def __init__(self, executable, data_dir):
        self.executable = Path(executable)
        self.data_dir = Path(data_dir)
        self.process = None
        self.session = None
        self.output = None
        self.log_path = None
        self._log = None
        self.started_at = None
        self.duration = None
        self._lock = threading.RLock()

    def _close_log(self):
        # finish/poll may run in a worker while window shutdown calls stop.
        with self._lock:
            stream, self._log = self._log, None
            if stream is not None:
                stream.close()

    def start(self, pid, seconds=30):
        if type(pid) is not int or not 1 <= pid <= 0xffffffff:
            raise PerformanceError('请填写有效的目标进程 PID。')
        if type(seconds) is not int or not 1 <= seconds <= 120:
            raise PerformanceError('采样时间须为 1 到 120 秒。')
        if self.process is not None and self.process.poll() is None:
            raise PerformanceError('已有采样正在进行。')
        if not self.executable.is_file():
            raise PerformanceError('未找到随包 PresentMon；仍可导入已有 CSV 分析。')
        self.data_dir.mkdir(parents=True, exist_ok=True)
        unique = uuid4().hex
        self.session = 'Zhujian-' + unique
        self.output = self.data_dir / f'frames-{unique}.csv'
        self.log_path = self.data_dir / f'capture-{unique}.log'
        self._log = self.log_path.open('wb')
        command = [str(self.executable), '--process_id', str(pid), '--timed', str(seconds),
                   '--terminate_after_timed', '--terminate_on_proc_exit',
                   '--session_name', self.session, '--output_file', str(self.output),
                   '--v1_metrics', '--no_console_stats', '--no_track_input']
        try:
            self.process = subprocess.Popen(command, stdout=self._log, stderr=subprocess.STDOUT,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as exc:
            self._close_log()
            raise PerformanceError(f'采样无法启动：{exc}') from exc
        self.started_at = time.monotonic()
        self.duration = seconds
        return self.output

    def poll(self):
        if self.process is None:
            return None
        code = self.process.poll()
        if code is not None:
            self._close_log()
        return code

    def finish(self):
        code = self.poll()
        if code is None:
            raise PerformanceError('采样尚未结束。')
        if code:
            try:
                with self.log_path.open('rb') as handle:
                    raw = handle.read(16384)
                encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8'
                detail = raw.decode(encoding, errors='replace').strip()
                detail = '\n'.join(detail.splitlines()[-5:])
            except OSError:
                detail = ''
            raise PerformanceError(f'系统未完成采样（退出码 {code}）。可能缺少 ETW 权限或目标已退出。'
                                   f'可导入外部采样 CSV。\n{detail[:1200]}\n日志：{self.log_path}')
        return read_csv(self.output)

    def stop(self):
        # A stop button worker and application close can arrive together.
        # Only one caller owns the bounded termination sequence.
        with self._lock:
            self._stop_owned()

    def _stop_owned(self):
        if self.process is None or self.poll() is not None:
            return
        # PresentMon's own command closes only the session we created.
        try:
            subprocess.run([str(self.executable), '--session_name', self.session,
                            '--terminate_existing_session'], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=3,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        finally:
            self._close_log()
