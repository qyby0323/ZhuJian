"""Bamboo-paper performance workspace backed by editable local source."""
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from studio.performance import CaptureJob, PerformanceError, read_csv, export_report, list_processes


class PerformancePage:
    def __init__(self, parent, app):
        import ui
        from studio.paper import PaperScroll
        self.app, self.root, self.ui = app, app.root, ui
        self.closed = False
        self.report = None
        self.capture = None
        self._capture_active = False
        self._busy = False
        self._events = queue.Queue()
        self._after = None
        self._series = None
        self.scroll = PaperScroll(parent, ui.BG)
        self.scroll.pack(fill='both', expand=True)
        app._header(self.scroll.body, '性能手记', '记录真实帧间隔，读懂每一次流畅与停顿。可采集指定进程，也可离线分析已有记录。')
        body = app._card(self.scroll.body)
        body.pack(fill='both', expand=True, padx=28, pady=(0, 24))
        controls = tk.Frame(body, bg=ui.WHITE)
        controls.pack(fill='x', padx=20, pady=(20, 8))
        controls.columnconfigure(0, weight=1)
        self.process_choice = ttk.Combobox(controls, state='readonly')
        self.process_choice.set('点击“刷新进程”选择目标，也可直接填 PID')
        self.process_choice.grid(row=0, column=0, sticky='ew', padx=(0, 10))
        self.process_choice.bind('<<ComboboxSelected>>', self._choose_process)
        self.refresh_button = app._button(controls, '刷新进程', self.refresh_processes)
        self.refresh_button.grid(row=0, column=1)
        capture_row = tk.Frame(body, bg=ui.WHITE)
        capture_row.pack(fill='x', padx=20, pady=8)
        app._label(capture_row, '进程 PID', 9).pack(side='left')
        self.pid = tk.StringVar()
        ttk.Entry(capture_row, textvariable=self.pid, width=9).pack(side='left', padx=(8, 16))
        app._label(capture_row, '采样秒数', 9).pack(side='left')
        self.duration = tk.StringVar(value='30')
        ttk.Combobox(capture_row, textvariable=self.duration, values=('15', '30', '60', '120'),
                     state='readonly', width=5).pack(side='left', padx=(8, 16))
        self.start_button = app._button(capture_row, '开始采样', self.start_capture, True)
        self.start_button.pack(side='left', padx=(0, 8))
        self.stop_button = app._button(capture_row, '停止', self.stop_capture, state='disabled')
        self.stop_button.pack(side='left')
        actions = tk.Frame(body, bg=ui.WHITE)
        actions.pack(fill='x', padx=20, pady=(8, 4))
        self.import_button = app._button(actions, '导入采样 CSV', self.import_csv)
        self.import_button.pack(side='left')
        self.export_button = app._button(actions, '导出分析 JSON', self.export, state='disabled')
        self.export_button.pack(side='left', padx=8)
        self.status = app._label(body, '尚未采样。没有帧数据时不显示估算 FPS。', 10, color=ui.MUTED)
        self.status.configure(justify='left')
        self.status.pack(fill='x', padx=20, pady=(10, 14))
        self.groups = ttk.Combobox(body, state='readonly')
        self.groups.pack(fill='x', padx=20, pady=(0, 14))
        self.groups.set('导入后按应用、PID 与交换链选择采样组')
        self.groups.bind('<<ComboboxSelected>>', lambda _e: self.render_group())
        metrics = tk.Frame(body, bg=ui.WHITE)
        metrics.pack(fill='x', padx=20)
        self.metric_labels = []
        for index, title in enumerate(('平均 FPS', '1% 低帧 FPS', 'P99 帧间隔 ms', '有效样本帧')):
            metrics.columnconfigure(index, weight=1)
            card = tk.Frame(metrics, bg=ui.WHITE)
            card.grid(row=0, column=index, sticky='ew', padx=4)
            app._label(card, title, 9, color=ui.MUTED).pack(anchor='w')
            number = app._label(card, '—', 24, color=ui.JADE_DARK)
            number.pack(anchor='w', pady=(5, 10))
            self.metric_labels.append(number)
        self.chart = tk.Canvas(body, height=210, bg=ui.WHITE, highlightthickness=0)
        self.chart.pack(fill='x', padx=20, pady=(8, 5))
        self.chart.bind('<Configure>', lambda _e: self.redraw())
        self.summary = app._label(body, '帧间隔曲线将在这里显示。', 9, color=ui.MUTED)
        self.summary.configure(justify='left')
        self.summary.pack(fill='x', padx=20, pady=(0, 12))
        note = ('统计仅分析所选进程和交换链，不混合多个程序。平均 FPS = 1000 / 平均帧间隔；'
                '1% 低帧取最慢 1% 样本的平均间隔倒数。帧数不足 100 时应谨慎比较。\n'
                '该指标描述呈现提交或 CPU 帧间隔，不等同于屏幕实际显示帧率或输入延迟。'
                '采样需要系统允许 ETW 访问；不会自动请求管理员权限，也不会注入游戏。')
        self.note = app._label(body, note, 9, color=ui.MUTED)
        self.note.configure(justify='left')
        self.note.pack(fill='x', padx=20, pady=(0, 20))
        body.bind('<Configure>', lambda e: [label.configure(wraplength=max(250, e.width - 44))
                  for label in (self.status, self.summary, self.note)])
        self._after = self.root.after(150, self._poll)

    def _set_busy(self, busy):
        self._busy = busy
        disabled = busy or self._capture_active
        for control in (self.start_button, self.import_button, self.refresh_button):
            control.configure(state='disabled' if disabled else 'normal')
        self.export_button.configure(state='normal' if self.report and not disabled else 'disabled')

    def _worker(self, kind, operation):
        if self.closed or self._busy:
            return False
        self._set_busy(True)
        def work():
            try:
                value = operation()
                if not self.closed:
                    self._events.put((kind, value, None))
            except Exception as exc:
                if not self.closed:
                    self._events.put((kind, None, str(exc)))
        threading.Thread(target=work, daemon=True, name='ZhujianPerformance').start()
        return True

    def refresh_processes(self):
        if self.closed or self._busy or self._capture_active:
            return
        self.status.configure(text='正在读取本机进程名称…')
        self._worker('processes', list_processes)

    def _choose_process(self, _event=None):
        index = self.process_choice.current()
        if 0 <= index < len(getattr(self, '_processes', [])):
            self.pid.set(str(self._processes[index][1]))

    def start_capture(self):
        if self.closed or self._busy or self._capture_active:
            return
        try:
            pid, duration = int(self.pid.get()), int(self.duration.get())
            project = Path(__file__).resolve().parents[1]
            folder = Path(self.app.settings.path).parent / 'studio' / 'performance'
            self.capture = CaptureJob(project / '_internal' / 'vendor_tools' / 'PresentMon.exe', folder)
            self.capture.start(pid, duration)
        except (ValueError, OSError) as exc:
            self.status.configure(text=f'未开始采样：{exc}')
            return
        self._capture_active = True
        self._set_busy(False)
        self.stop_button.configure(state='normal')
        self.status.configure(text=f'正在采集 PID {pid}，请在目标程序中完成要记录的操作。')

    def stop_capture(self):
        if self.closed or not self.capture or not self._capture_active:
            return
        self.stop_button.configure(state='disabled')
        self._capture_active = False
        capture = self.capture
        self.status.configure(text='正在结束本次采样…')
        self._worker('stopped', capture.stop)

    def import_csv(self):
        path = filedialog.askopenfilename(parent=self.root, title='导入 PresentMon 帧间隔记录',
                                         filetypes=[('采样 CSV', '*.csv'), ('所有文件', '*.*')])
        if path:
            self.load_path(path)

    def load_path(self, path):
        if self.closed or self._busy or self._capture_active:
            return
        self.status.configure(text='正在分析采样数据…')
        self._worker('report', lambda: read_csv(path))

    def export(self):
        if self.report is None:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title='导出性能分析',
                 defaultextension='.json', initialfile='竹间-性能分析.json', filetypes=[('JSON 报告', '*.json')])
        if path:
            try:
                export_report(self.report, path)
                self.status.configure(text=f'分析报告已保存：{path}')
            except (OSError, ValueError) as exc:
                self.status.configure(text=f'报告未保存：{exc}')

    def show_report(self, report):
        self.report = report
        self.groups.configure(values=[group.label for group in report.series])
        self.groups.current(0)
        self.render_group()
        self.status.configure(text=f'已分析 {report.source.name}：{report.rows} 行，'
                              f'{len(report.series)} 个采样组，忽略 {report.rejected} 行无效间隔。')
        self._set_busy(False)

    def render_group(self):
        if self.report is None:
            return
        index = self.groups.current()
        self._series = self.report.series[max(0, index)]
        stats = self._series.statistics()
        def fps_text(value):
            return f'{value:.1f}' if value < 100000 else f'{value:.2e}'
        values = (fps_text(stats['average_fps']), fps_text(stats['one_percent_low_fps']),
                  f"{stats['p99_frame_ms']:.2f}", str(stats['frames']))
        for label, value in zip(self.metric_labels, values):
            label.configure(text=value)
        self.summary.configure(text=f"数据列：{self.report.metric} · 有效间隔合计 {stats['summed_intervals_seconds']:.2f} 秒 · "
                                    f"最长间隔 {stats['max_frame_ms']:.2f} ms · 无效行 {stats['rejected_rows']}\n"
                                    '横轴为样本顺序；较多样本按区间取最大值显示，以保留尖峰。')
        self.redraw()

    def redraw(self):
        if self.closed:
            return
        self.chart.delete('plot')
        if self._series is None:
            return
        color = getattr(getattr(self.app, 'runtime_theme', None), 'map_color', lambda value: value)
        values = self._series.intervals
        width, height = max(200, self.chart.winfo_width()), 210
        left, right, top, bottom = 58, width - 12, 15, height - 28
        maximum = max(values) * 1.08
        for fraction in (0, .5, 1):
            y = bottom - (bottom - top) * fraction
            self.chart.create_line(left, y, right, y, fill=color(self.ui.BORDER), tags='plot')
            self.chart.create_text(left - 7, y, text=f'{maximum * fraction:.1f}', anchor='e',
                                   fill=color(self.ui.MUTED), font=('Microsoft YaHei UI', 8), tags='plot')
        points = []
        bins = min(len(values), max(2, min(500, width - 70)))
        for index in range(bins):
            start = index * len(values) // bins
            end = max(start + 1, (index + 1) * len(values) // bins)
            value = max(values[start:end])
            x = left + (right - left) * index / max(1, bins - 1)
            y = bottom - (bottom - top) * value / maximum
            points.extend((x, y))
        if len(points) >= 4:
            self.chart.create_line(*points, fill=color(self.ui.JADE_DARK), width=2, tags='plot')
        else:
            x, y = points
            self.chart.create_oval(x-3, y-3, x+3, y+3, fill=color(self.ui.JADE_DARK), tags='plot')
        self.chart.create_text(left, height - 12, text='1', anchor='w', fill=color(self.ui.MUTED), tags='plot')
        self.chart.create_text(right, height - 12, text=str(len(values)), anchor='e', fill=color(self.ui.MUTED), tags='plot')

    def _poll(self):
        if self.closed:
            return
        try:
            while True:
                kind, value, error = self._events.get_nowait()
                self._set_busy(False)
                if error:
                    previous = (f'新记录未完成分析，下方仍为「{self.report.source.name}」的结果。\n'
                                if kind == 'report' and self.report is not None else '')
                    self.status.configure(text=previous + error)
                elif kind == 'processes':
                    self._processes = value
                    self.process_choice.configure(values=[f'{name} · PID {pid}' for name, pid in value])
                    self.status.configure(text='请选择正在运行的游戏或图形程序，确认 PID 后开始采样。')
                elif kind == 'report':
                    self.show_report(value)
                elif kind == 'stopped':
                    self.status.configure(text=f'采样已停止。原始文件保留在 {self.capture.output}；可导入已写入的帧数据。')
        except queue.Empty:
            pass
        if self._capture_active and self.capture.poll() is not None:
            self._capture_active = False
            self.stop_button.configure(state='disabled')
            self._worker('report', self.capture.finish)
        elif self._capture_active:
            elapsed = int(time.monotonic() - self.capture.started_at)
            if elapsed > self.capture.duration + 10:
                self.stop_capture()
            else:
                self.status.configure(text=f'正在采样 {elapsed} / {self.capture.duration} 秒；请保持目标程序运行。')
        self._after = self.root.after(150, self._poll)

    def close(self):
        self.closed = True
        if self._after:
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self.capture:
            self.capture.stop()


def build(parent, app):
    return PerformancePage(parent, app)
