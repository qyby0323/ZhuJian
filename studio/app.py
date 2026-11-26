"""Editable desktop shell and daily workflows over the recovered engine."""
from datetime import date, datetime
from pathlib import Path
import time
from uuid import uuid4
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import ui
from studio import theme, brand
from studio.navigation import GROUPS, TITLES, matches
from studio.focus import FocusTimer, FocusHistory, FocusHistoryError
from studio.focus_session import FocusSessionStore
from studio.paper import Bamboo, PaperScroll
from studio.compat import install as install_compat
from studio.services_compat import install as install_services
from studio.capabilities import install as install_capabilities
from studio.layout import install_planner_actions

theme.install_palette()
brand.install(ui)
install_compat()
install_services()
install_capabilities()


class StudioApp(ui.WonderGateApp):
    def __init__(self, *args, **kwargs):
        self._studio_ready = False
        self._focus_job = None
        self._undo_task = None
        self._last_focus_error = ''
        self._focus_notice = ''
        self._focus_pending = []
        self._focus_checkpoint_at = 0.0
        super().__init__(*args, **kwargs)
        self._planner_action_row = install_planner_actions(self)
        if not self.safe_mode:
            self._build_studio_extensions()
        self.root.title(brand.TITLE)
        if brand.ICON.is_file():
            self.root.iconbitmap(str(brand.ICON))
        self.root.geometry('1380x900')
        self.root.minsize(980, 680)
        self.root.bind('<Control-k>', self._focus_navigation, add='+')
        self.root.bind('<Control-n>', lambda e: self._quick_dialog('task'), add='+')
        self._studio_ready = True
        if not self.safe_mode:
            self._focus_tick()
            if not self.background_start:
                self.show_page('home')

    def _styles(self):
        super()._styles()
        theme.tune_styles(self)

    def apply_runtime_theme(self):
        super().apply_runtime_theme()
        if not self.closed:
            theme.apply_controls(self)
            if hasattr(self, 'bamboo_art'):
                self.bamboo_art.configure(highlightthickness=0, bd=0, takefocus=0)
                self.bamboo_art.color = self.runtime_theme.map_color
                self.bamboo_art._draw()
            if hasattr(self, '_nav_canvas'):
                self._nav_canvas.configure(highlightthickness=0)
            def quiet_paper_scroll(widget):
                if isinstance(widget, PaperScroll):
                    widget.canvas.configure(highlightthickness=0, bd=0)
                for child in widget.winfo_children():
                    quiet_paper_scroll(child)
            quiet_paper_scroll(self.root)
            if hasattr(self, 'performance_page'):
                self.performance_page.redraw()

    def _header(self, page, title, subtitle=''):
        row = tk.Frame(page, bg=ui.BG)
        row.pack(fill='x', padx=28, pady=(25, 18))
        tk.Frame(row, bg=ui.JADE, width=3, height=52).pack(side='left', fill='y', padx=(0, 15))
        copy = tk.Frame(row, bg=ui.BG)
        copy.pack(side='left', fill='x', expand=True)
        tk.Label(copy, text=title, font=self.title_font, bg=ui.BG, fg=ui.INK, anchor='w').pack(fill='x')
        if subtitle:
            label = tk.Label(copy, text=subtitle, font=self.small_font, bg=ui.BG,
                             fg=ui.MUTED, anchor='w', justify='left', wraplength=700)
            label.pack(fill='x', pady=(7, 0))
            copy.bind('<Configure>', lambda e: label.configure(wraplength=max(250, e.width)))
        return row

    def _button(self, parent, text, command, primary=False, **kwargs):
        return tk.Button(parent, text=text, command=command, font=self.body_font,
                         bg=ui.JADE_DARK if primary else ui.WHITE,
                         fg=theme.BUTTON_TEXT if primary else ui.INK,
                         activebackground=ui.JADE_PALE, activeforeground=ui.INK,
                         relief='flat', bd=0, cursor='hand2', padx=16, pady=9,
                         highlightthickness=1, highlightbackground=ui.BORDER, **kwargs)

    def _shell(self):
        self.sidebar = tk.Frame(self.root, width=226, bg=ui.SIDEBAR)
        self.sidebar.pack(side='left', fill='y')
        self.sidebar.pack_propagate(False)
        brand = tk.Frame(self.sidebar, bg=ui.SIDEBAR)
        brand.pack(fill='x', padx=22, pady=(27, 18))
        tk.Label(brand, text='竹间', bg=ui.SIDEBAR, fg=ui.INK,
                 font=self.brand_font, anchor='w').pack(fill='x')
        tk.Label(brand, text='竹 间 一 隅   ·   安 放 日 常', bg=ui.SIDEBAR, fg=ui.MUTED,
                 font=self.small_font, anchor='w').pack(fill='x', pady=(5, 0))
        tk.Frame(self.sidebar, bg=ui.BORDER, height=1).pack(fill='x', padx=22, pady=(0, 16))
        self.nav_query = tk.StringVar()
        self.nav_entry = ttk.Entry(self.sidebar, textvariable=self.nav_query)
        self.nav_entry.pack(fill='x', padx=18, pady=(0, 5))
        tk.Label(self.sidebar, text='查找功能  ·  Ctrl+K', bg=ui.SIDEBAR, fg=ui.MUTED,
                 font=('Microsoft YaHei UI', 8), anchor='w').pack(fill='x', padx=20, pady=(0, 10))
        self.local_label = tk.Label(self.sidebar, text='●  本地工作空间', bg=ui.SIDEBAR,
                                    fg=ui.JADE_DARK, font=self.small_font, anchor='w')
        self.hotkey_label = tk.Label(self.sidebar, text='Ctrl+N  新建计划\nCtrl+B  收起侧栏',
                                     bg=ui.SIDEBAR, fg=ui.MUTED, justify='left',
                                     font=('Microsoft YaHei UI', 8), anchor='w')
        self.hotkey_label.pack(side='bottom', fill='x', padx=22, pady=(4, 18))
        self.local_label.pack(side='bottom', fill='x', padx=22)
        nav_area = tk.Frame(self.sidebar, bg=ui.SIDEBAR)
        nav_area.pack(fill='both', expand=True)
        self._nav_canvas = tk.Canvas(nav_area, bg=ui.SIDEBAR, highlightthickness=0, width=210)
        scrollbar = ttk.Scrollbar(nav_area, orient='vertical', command=self._nav_canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self._nav_canvas.pack(side='left', fill='both', expand=True)
        self._nav_canvas.configure(yscrollcommand=scrollbar.set)
        self._nav_inner = tk.Frame(self._nav_canvas, bg=ui.SIDEBAR)
        window = self._nav_canvas.create_window(0, 0, window=self._nav_inner, anchor='nw')
        self._nav_inner.bind('<Configure>', lambda e: self._nav_canvas.configure(scrollregion=self._nav_canvas.bbox('all')))
        self._nav_canvas.bind('<Configure>', lambda e: self._nav_canvas.itemconfigure(window, width=e.width))
        self._nav_groups = []
        for label, items in GROUPS:
            heading = tk.Label(self._nav_inner, text=label, anchor='w', bg=ui.SIDEBAR,
                               fg=ui.MUTED, font=('Microsoft YaHei UI', 8, 'bold'))
            heading.pack(fill='x', padx=22, pady=(15, 6))
            self._nav_groups.append((heading, items))
            for key, text in items:
                control = tk.Button(self._nav_inner, text='  '+text, anchor='w', bg=ui.SIDEBAR,
                                    fg=ui.INK, activebackground=ui.JADE_PALE, activeforeground=ui.INK,
                                    font=self.body_font, bd=0, highlightthickness=0, padx=14, pady=8,
                                    cursor='hand2', command=lambda k=key: self.show_page(k))
                control.pack(fill='x', padx=10, pady=1)
                required = ui.PAGE_MODULES.get(key)
                if key == 'hardware_insights' and not self.safe_mode:
                    required = None  # Recorded-frame analysis works without monitoring.
                if (required and not self.module_policy.enabled(required)) or (self.safe_mode and key in ('home', 'focus', 'transfer')):
                    control.configure(state='disabled', disabledforeground=ui.MUTED)
                control.bind('<FocusIn>', lambda e: self._reveal_nav_control(e.widget))
                self.nav[key] = control
        self.nav_query.trace_add('write', self._filter_nav)
        self.nav_entry.bind('<Return>', self._open_first_match)
        self.root.bind_all('<MouseWheel>', self._scroll_nav, add='+')
        self.workspace = tk.Frame(self.root, bg=ui.BG)
        self.workspace.pack(side='left', fill='both', expand=True)
        bar = tk.Frame(self.workspace, bg=ui.WHITE, height=60, highlightthickness=1, highlightbackground=ui.BORDER)
        bar.pack(fill='x')
        bar.pack_propagate(False)
        self.sidebar_toggle_button = self._button(bar, '☰', self.toggle_sidebar)
        self.sidebar_toggle_button.pack(side='left', padx=(16, 10), pady=9)
        self.crumb = tk.Label(bar, text='工作台', font=self.body_font, bg=ui.WHITE, fg=ui.INK)
        self.crumb.pack(side='left')
        self.app_label = tk.Label(bar, text='日 用 工 作 台', bg=ui.WHITE, fg=ui.MUTED, font=self.small_font)
        self.app_label.pack(side='left', padx=14)
        self._button(bar, '+  新建', self._new_menu, primary=True).pack(side='right', padx=18, pady=9)
        self.theme_button = self._button(bar, '昼 / 夜', self._toggle_theme)
        self.theme_button.pack(side='right', padx=8, pady=9)
        self._button(bar, '搜索全部内容', lambda: self.show_page('search')).pack(side='right', pady=9)
        self.host = tk.Frame(self.workspace, bg=ui.BG)
        self.host.pack(fill='both', expand=True)

    def _toggle_theme(self):
        current = self.settings.get('theme', 'light')
        self.settings.set('theme', 'night' if current == 'light' else 'light')
        self.apply_runtime_theme()

    def _filter_nav(self, *_):
        for heading, items in self._nav_groups:
            heading.pack_forget()
            for key, _ in items:
                self.nav[key].pack_forget()
        for heading, items in self._nav_groups:
            visible = [key for key, _ in items if matches(key, self.nav_query.get())]
            if visible:
                heading.pack(fill='x', padx=22, pady=(15, 6))
            for key in visible:
                self.nav[key].pack(fill='x', padx=10, pady=1)
        self._nav_canvas.yview_moveto(0)

    def _open_first_match(self, _event=None):
        for key, button in self.nav.items():
            if matches(key, self.nav_query.get()) and button.cget('state') != 'disabled':
                self.show_page(key)
                break
        return 'break'

    def _focus_navigation(self, _event=None):
        if not self.sidebar_visible:
            self.toggle_sidebar()
        self.nav_entry.focus_set()
        self.nav_entry.selection_range(0, 'end')
        return 'break'

    def _scroll_nav(self, event):
        widget = event.widget
        while widget is not None:
            if widget == self.sidebar:
                self._nav_canvas.yview_scroll(-int(event.delta/120), 'units')
                return 'break'
            widget = getattr(widget, 'master', None)

    def _reveal_nav_control(self, widget):
        if not widget.winfo_ismapped():
            return
        total = max(self._nav_inner.winfo_height(), 1)
        top, bottom = self._nav_canvas.yview()
        y = widget.winfo_y()
        if y / total < top or (y + widget.winfo_height()) / total > bottom:
            self._nav_canvas.yview_moveto(max(0, y / total - .08))

    def _build_pages(self):
        super()._build_pages()
        if self.safe_mode:
            return
        self.focus_timer = FocusTimer()
        self._focus_dir = Path(self.settings.path).parent / 'studio'
        self._session_id = uuid4().hex
        try:
            self.focus_history = FocusHistory(self._focus_dir)
        except FocusHistoryError as exc:
            self.focus_history = None
            self._last_focus_error = str(exc)
        try:
            self.focus_session = FocusSessionStore(self._focus_dir)
            active = self.focus_session.active
            if active:
                self.focus_timer.restore_paused(active['seconds'], active['remaining'])
                self._session_title = active['title']
                self._session_id = active['session_id']
                self._focus_notice = '已恢复上次专注，点击「继续专注」接着完成。'
        except FocusHistoryError as exc:
            self.focus_session = None
            self._last_focus_error = str(exc)
        self._home_page()
        self._focus_page()

    def _build_studio_extensions(self):
        # Legacy controllers add optional pages after _build_pages returns.
        # Replace the route only once that construction has finished.
        from studio.performance_ui import build as build_performance
        from studio.transfer_ui import build as build_transfer
        self._legacy_performance_page = self.pages.get('hardware_insights')
        if self._legacy_performance_page is not None:
            self._legacy_performance_page.pack_forget()
        self.performance_page = build_performance(self._new_page('hardware_insights'), self)
        self.transfer_page = build_transfer(self._new_page('transfer'), self)

    def _card(self, parent):
        return tk.Frame(parent, bg=ui.WHITE, highlightthickness=1, highlightbackground=ui.BORDER)

    def _label(self, parent, text, size=10, bold=False, color=None, bg=None):
        return tk.Label(parent, text=text, bg=bg or ui.WHITE, fg=color or ui.INK,
                        font=(self.paper_font if size >= 12 else 'Microsoft YaHei UI', size, 'bold' if bold else 'normal'), anchor='w')

    def _home_page(self):
        page = self._new_page('home')
        self.home_scroll = PaperScroll(page, ui.BG)
        self.home_scroll.pack(fill='both', expand=True)
        body = tk.Frame(self.home_scroll.body, bg=ui.BG)
        body.pack(fill='both', expand=True, padx=28, pady=24)
        hero = tk.Frame(body, bg=theme.HERO)
        hero.pack(fill='x')
        self.bamboo_art = Bamboo(hero, width=240, height=175)
        self.bamboo_art.place(relx=1, rely=1, anchor='se', width=240, relheight=1)
        self._label(hero, '清 竹 笺   /   今 日', 9, color=theme.HERO_MUTED, bg=theme.HERO).pack(anchor='w', padx=26, pady=(24, 12))
        self._label(hero, '清风入室，日有所记。', 28, False, theme.HERO_TEXT, theme.HERO).pack(anchor='w', padx=24)
        self.home_date = self._label(hero, '', 10, color=theme.HERO_MUTED, bg=theme.HERO)
        self.home_date.pack(anchor='w', padx=26, pady=(15, 25))
        metrics = tk.Frame(body, bg=ui.BG)
        metrics.pack(fill='x', pady=18)
        self._metric_labels = []
        self._metric_cards = []
        for i, title in enumerate(('今日待办', '今日已完成', '灵感与笔记', '今日专注 · 分钟')):
            metrics.columnconfigure(i, weight=1, uniform='metrics')
            card = self._card(metrics)
            self._metric_cards.append(card)
            card.grid(row=0, column=i, sticky='ew', padx=(0 if i == 0 else 7, 0 if i == 3 else 7))
            self._label(card, title, 9, color=ui.MUTED).pack(anchor='w', padx=18, pady=(12, 3))
            value = self._label(card, '—', 25, True)
            value.pack(anchor='w', padx=17, pady=(0, 10))
            self._metric_labels.append(value)
        content = tk.Frame(body, bg=ui.BG)
        content.pack(fill='both', expand=True)
        content.columnconfigure(0, weight=3, uniform='body')
        content.columnconfigure(1, weight=2, uniform='body')
        content.rowconfigure(0, weight=1)
        tasks = self._card(content)
        tasks.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
        heading = tk.Frame(tasks, bg=ui.WHITE)
        heading.pack(fill='x', padx=18, pady=(17, 12))
        self._label(heading, '今日事笺', 17).pack(side='left')
        self._button(heading, '全部计划  →', lambda: self.show_page('planner_plus')).pack(side='right')
        add = tk.Frame(tasks, bg=ui.WHITE)
        add.pack(fill='x', padx=18, pady=(0, 10))
        self.task_input = tk.StringVar()
        entry = ttk.Entry(add, textvariable=self.task_input)
        entry.pack(side='left', fill='x', expand=True, ipady=5)
        entry.bind('<Return>', lambda e: self._add_home_task())
        self._button(add, '+ 添加', self._add_home_task, True).pack(side='right', padx=(8, 0))
        self._label(tasks, '输入一件想完成的事，按 Enter 添加到今天', 8, color=ui.MUTED).pack(anchor='w', padx=19)
        self.task_rows = tk.Frame(tasks, bg=ui.WHITE)
        self.task_rows.pack(fill='both', expand=True, padx=18, pady=12)
        self.home_feedback = self._label(tasks, '', 9, color=ui.JADE_DARK)
        self.home_feedback.pack(fill='x', padx=18, pady=(0, 4))
        self.undo_button = self._button(tasks, '撤销上次完成操作', self._undo_complete)
        self.undo_button.pack(anchor='w', padx=18, pady=(0, 14))
        self.undo_button.configure(state='disabled')
        right = tk.Frame(content, bg=ui.BG)
        right.grid(row=0, column=1, sticky='nsew')
        focus = self._card(right)
        focus.pack(fill='x')
        self._label(focus, '静 心 一 刻', 16).pack(anchor='w', padx=20, pady=(18, 8))
        self.home_timer = self._label(focus, '25:00', 33, True, ui.JADE_DARK)
        self.home_timer.pack(anchor='w', padx=20)
        self._label(focus, '心无旁骛，自有所得。', 9, color=ui.MUTED).pack(anchor='w', padx=20, pady=6)
        self._button(focus, '进入专注时光  →', lambda: self.show_page('focus'), True).pack(anchor='w', padx=20, pady=(8, 18))
        notes = self._card(right)
        notes.pack(fill='both', expand=True, pady=(14, 0))
        self._label(notes, '拾 得 · 灵 感', 16).pack(anchor='w', padx=20, pady=(17, 9))
        self.note_preview = self._label(notes, '', 10, color=ui.MUTED)
        self.note_preview.configure(justify='left', wraplength=270)
        self.note_preview.pack(fill='x', padx=20, pady=4)
        self._button(notes, '+ 记一笔', lambda: self._quick_dialog('note')).pack(anchor='w', padx=20, pady=(10, 17))
        footer = tk.Frame(body, bg=ui.BG)
        footer.pack(fill='x', pady=(20, 0))
        self._label(footer, '竹影摇窗，纸短情长。', 11, color=ui.MUTED, bg=ui.BG).pack(side='left')
        self._label(footer, '日用', 11, color=theme.SEAL, bg=ui.BG).pack(side='right')
        self._home_columns = None
        def reflow(event):
            columns = 1 if event.width < 900 else 2
            if columns != self._home_columns:
                self._home_columns = columns
                content.columnconfigure(0, weight=3 if columns == 2 else 1)
                content.columnconfigure(1, weight=2 if columns == 2 else 0)
                tasks.grid_configure(row=0, column=0, padx=(0, 14 if columns == 2 else 0))
                right.grid_configure(row=0 if columns == 2 else 1,
                                     column=1 if columns == 2 else 0,
                                     pady=(0, 0) if columns == 2 else (14, 0))
                for index, card in enumerate(self._metric_cards):
                    card.grid_configure(row=index//2 if columns == 1 else 0,
                                        column=index%2 if columns == 1 else index,
                                        padx=(0 if index % (2 if columns == 1 else 4) == 0 else 7,
                                              0 if index % (2 if columns == 1 else 4) == (1 if columns == 1 else 3) else 7),
                                        pady=(0, 10 if columns == 1 else 0))
                for index in range(4):
                    metrics.columnconfigure(index, weight=1 if columns == 2 or index < 2 else 0,
                                            uniform='metrics' if columns == 2 or index < 2 else '')
            available = event.width if columns == 1 else int(event.width*.4)
            self.note_preview.configure(wraplength=max(220, available-56))
        content.bind('<Configure>', reflow)

    def _refresh_home(self):
        if 'home' not in self.pages:
            return
        today = date.today()
        self.home_date.configure(text=f'{today:%Y 年 %m 月 %d 日}  ·  星期' + '一二三四五六日'[today.weekday()])
        tasks = self.plans.for_day(today)
        done = sum(bool(t.get('completed')) for t in tasks)
        notes = self.notes.quick_notes()
        stats = self._focus_stats()
        minutes = f"{stats['minutes']:g}" if stats else '—'
        for label, value in zip(self._metric_labels, (len(tasks)-done, done, len(notes)+len(self.notes.formal_notes()), minutes)):
            label.configure(text=str(value))
        for child in self.task_rows.winfo_children():
            child.destroy()
        ordered = sorted(tasks, key=lambda t: (bool(t.get('completed')), t.get('priority') != 'high', t.get('time', '')))
        if not ordered:
            self._label(self.task_rows, '今天还没有计划', 14, True).pack(anchor='w', pady=(20, 8))
            self._label(self.task_rows, '从一件小事开始，把想法变成行动。', 9, color=ui.MUTED).pack(anchor='w')
        for task in ordered[:5]:
            row = tk.Frame(self.task_rows, bg=ui.WHITE)
            row.pack(fill='x', pady=6)
            completed = bool(task.get('completed'))
            self._button(row, '✓' if completed else '○', lambda t=task: self._complete(t)).pack(side='left')
            text = tk.Frame(row, bg=ui.WHITE)
            text.pack(side='left', fill='x', expand=True, padx=10)
            self._label(text, task['title'][:35], 10, color=ui.MUTED if completed else ui.INK).pack(fill='x')
            details = task.get('time') or '时间自由'
            if task.get('priority') == 'high':
                details += '  ·  优先处理'
            self._label(text, details, 8, color=ui.MUTED).pack(fill='x', pady=(3, 0))
        if len(ordered) > 5:
            self._label(self.task_rows, f'还有 {len(ordered)-5} 项，请在「计划与日历」中查看', 9, color=ui.MUTED).pack(anchor='w', pady=8)
        self.note_preview.configure(text=(notes[0].get('content', '')[:90] if notes else '想法、摘录、今天的小发现。\n随手写下，稍后慢慢整理。'))
        self.schedule_runtime_theme()

    def _add_home_task(self):
        title = self.task_input.get().strip()
        if not title:
            self.home_feedback.configure(text='先写下计划内容，再添加。')
            return
        try:
            self.plans.add(date.today(), title)
        except (OSError, ValueError) as exc:
            messagebox.showerror('未能保存计划', str(exc), parent=self.root)
            return
        self.task_input.set('')
        self.home_feedback.configure(text='已添加到今日计划')
        self._refresh_home()

    def _complete(self, task):
        try:
            old = bool(task.get('completed'))
            self.plans.set_completed(task['id'], not old)
            self._undo_task = (task['id'], old)
            self.undo_button.configure(state='normal')
            self.home_feedback.configure(text='已更新计划，可撤销本次操作')
            self._refresh_home()
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror('未能更新计划', str(exc), parent=self.root)

    def _undo_complete(self):
        if self._undo_task is None:
            return
        try:
            self.plans.set_completed(*self._undo_task)
            self._undo_task = None
            self.undo_button.configure(state='disabled')
            self.home_feedback.configure(text='已撤销')
            self._refresh_home()
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror('未能撤销', str(exc), parent=self.root)

    def _new_menu(self):
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label='新建今日计划  Ctrl+N', command=lambda: self._quick_dialog('task'))
        menu.add_command(label='写一则随手记', command=lambda: self._quick_dialog('note'))
        menu.add_command(label='收藏文件或网页', command=lambda: self.show_page('inbox'))
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def _quick_dialog(self, kind):
        dialog = tk.Toplevel(self.root)
        dialog.title('新建今日计划' if kind == 'task' else '写一则随手记')
        left = max(0, min(self.root.winfo_screenwidth()-540,
                          self.root.winfo_rootx()+(self.root.winfo_width()-520)//2))
        top = max(0, min(self.root.winfo_screenheight()-390,
                         self.root.winfo_rooty()+(self.root.winfo_height()-350)//2))
        dialog.geometry(f'520x350+{left}+{top}')
        dialog.minsize(400, 280)
        dialog.configure(bg=ui.BG)
        dialog.transient(self.root)
        self._label(dialog, '写下要做的事' if kind == 'task' else '此刻，有什么想法？', 17, True, bg=ui.BG).pack(anchor='w', padx=24, pady=(23, 16))
        actions = tk.Frame(dialog, bg=ui.BG)
        actions.pack(side='bottom', fill='x', padx=24, pady=18)
        editor = tk.Text(dialog, wrap='word', font=self.body_font, bd=0, padx=12, pady=12,
                         bg=ui.WHITE, fg=ui.INK, insertbackground=ui.INK, undo=True)
        editor.pack(fill='both', expand=True, padx=24)
        def save(_event=None):
            value = editor.get('1.0', 'end-1c').strip()
            if not value:
                editor.focus_set()
                return 'break'
            try:
                if kind == 'task':
                    self.plans.add(date.today(), value)
                else:
                    self.notes.add_quick(value)
            except (OSError, ValueError) as exc:
                messagebox.showerror('保存失败', str(exc), parent=dialog)
                return 'break'
            dialog.destroy()
            if not self.safe_mode:
                self._refresh_home()
            if self.active_page in ('quick', 'plans', 'planner_plus'):
                self.show_page(self.active_page)
            return 'break'
        self._button(actions, '保存  Ctrl+Enter', save, True).pack(side='right')
        dialog.bind('<Control-Return>', save)
        dialog.bind('<Escape>', lambda e: dialog.destroy())
        dialog.grab_set()
        editor.focus_set()
        self.schedule_runtime_theme()
        return 'break'

    def _focus_page(self):
        page = self._new_page('focus')
        scroll = PaperScroll(page, ui.BG)
        scroll.pack(fill='both', expand=True)
        self._header(scroll.body, '专注时光', '静心落笔，只做一事。完成的每一段时光，都在此留下记录。')
        body = self._card(scroll.body)
        body.pack(fill='both', expand=True, padx=28, pady=(0, 24))
        self.focus_title = tk.StringVar(value=getattr(self, '_session_title', '一段专注时光'))
        ttk.Entry(body, textvariable=self.focus_title, justify='center', width=40).pack(pady=(30, 12), ipady=5)
        self.focus_clock = tk.Label(body, text='25:00', bg=ui.WHITE, fg=ui.JADE_DARK, font=('Georgia', 72))
        self.focus_clock.pack(pady=10)
        presets = tk.Frame(body, bg=ui.WHITE)
        presets.pack()
        for minutes in (15, 25, 45, 60):
            self._button(presets, f'{minutes} 分钟', lambda m=minutes: self._focus_preset(m)).pack(side='left', padx=5)
        actions = tk.Frame(body, bg=ui.WHITE)
        actions.pack(pady=20)
        self.focus_action = self._button(actions, '开始专注', self._focus_toggle, True)
        self.focus_action.pack(side='left', padx=6)
        self._button(actions, '重置', self._focus_reset).pack(side='left', padx=6)
        self.focus_status = self._label(body, '准备好了，就开始吧。', 10, color=ui.MUTED)
        self.focus_status.pack(pady=4)
        body.bind('<Configure>', lambda e: self.focus_status.configure(wraplength=max(240, e.width-48)))
        self.focus_summary = self._label(body, '', 11, True)
        self.focus_summary.pack(pady=(20, 8))
        self._button(body, '导出专注记录 CSV', self._focus_export).pack(pady=8)
        self._button(body, '重试保存与恢复', self._focus_retry).pack(pady=(0, 20))
        if self._last_focus_error:
            self.focus_status.configure(text='历史记录无法读取；请保留原文件并检查，计时仍可使用。')

    def _focus_preset(self, minutes):
        self._finish_focus_if_due()
        if self.focus_timer.state in ('running', 'paused'):
            if not messagebox.askyesno('重新计时', '当前专注尚未完成，确定放弃并更换时长？', parent=self.root):
                return
        self._finish_focus_if_due()
        self.focus_timer.reset(minutes*60)
        self._focus_notice = ''
        self._save_focus_checkpoint()
        self._render_focus()

    def _focus_toggle(self):
        self._finish_focus_if_due()
        state = self.focus_timer.state
        if state == 'running':
            self.focus_timer.pause()
            self._finish_focus_if_due()
        elif state == 'paused':
            self.focus_timer.resume()
        else:
            self._finish_focus_if_due()
            self.focus_timer.reset()
            self._session_title = self.focus_title.get().strip() or '一段专注时光'
            self._session_id = uuid4().hex
            self.focus_timer.start()
        self._focus_notice = ''
        self._save_focus_checkpoint()
        self._render_focus()

    def _focus_reset(self):
        self._finish_focus_if_due()
        if self.focus_timer.state in ('running', 'paused'):
            if not messagebox.askyesno('重置计时', '放弃当前未完成的专注？', parent=self.root):
                return
        self._finish_focus_if_due()
        self.focus_timer.reset()
        self._focus_notice = ''
        self._save_focus_checkpoint()
        self._render_focus()

    def _render_focus(self):
        seconds = self.focus_timer.remaining_seconds
        clock = f'{seconds//60:02d}:{seconds%60:02d}'
        self.focus_clock.configure(text=clock)
        self.home_timer.configure(text=clock)
        state = self.focus_timer.state
        self.focus_action.configure(text={'idle':'开始专注', 'running':'暂停', 'paused':'继续专注', 'completed':'再来一段'}[state])
        self.focus_status.configure(text=self._last_focus_error or self._focus_notice or {'idle':'准备好了，就开始吧。', 'running':'专注中，保持自己的节奏。', 'paused':'已暂停，休息一下再继续。', 'completed':'这一段专注已完成。起身活动一下吧。'}[state])
        stats = self._focus_stats()
        if stats is not None:
            self.focus_summary.configure(text=f"今日完成 {stats['count']} 段专注 · 累计 {stats['minutes']:g} 分钟")
        else:
            self.focus_summary.configure(text='专注记录暂不可用')

    def _focus_stats(self):
        try:
            return self.focus_history.today_stats() if self.focus_history else None
        except (FocusHistoryError, OSError, ValueError):
            self._last_focus_error = '历史文件无法读取，原文件已保留。'
            return None

    def _finish_focus_if_due(self):
        if self.focus_timer.tick():
            entry = {'title': getattr(self, '_session_title', '一段专注时光'),
                     'seconds': self.focus_timer.duration,
                     'completed_at': datetime.now().astimezone().isoformat(timespec='seconds'),
                     'session_id': self._session_id}
            self._focus_pending.append(entry)
            self._flush_focus_pending()
            self.root.bell()
            self._refresh_home()

    def _flush_focus_pending(self):
        try:
            if self.focus_session is None:
                # Re-open only after a valid file becomes available; never reset it.
                self.focus_session = FocusSessionStore(self._focus_dir)
            for entry in self._focus_pending[:]:
                self.focus_session.complete(entry)
                self._focus_pending.remove(entry)
            if self.focus_history is None:
                self.focus_history = FocusHistory(self._focus_dir)
            self.focus_session.flush(self.focus_history)
            self._last_focus_error = ''
            return True
        except (FocusHistoryError, OSError, ValueError) as exc:
            self._last_focus_error = '保存暂未完成，将自动重试。' + str(exc)
            return False

    def _save_focus_checkpoint(self):
        self._focus_checkpoint_at = time.monotonic()
        try:
            if self.focus_session is None:
                self.focus_session = FocusSessionStore(self._focus_dir)
            state = self.focus_timer.state
            remaining = self.focus_timer.remaining_seconds
            state = self.focus_timer.state
            if state == 'completed':
                # The deadline may fall between the scheduled tick and capture.
                self._finish_focus_if_due()
                remaining = 0
            active = None
            if state in ('running', 'paused') and remaining > 0:
                active = {'title': getattr(self, '_session_title', '一段专注时光'),
                          'seconds': self.focus_timer.duration, 'remaining': remaining,
                          'session_id': self._session_id}
            self.focus_session.checkpoint(active)
            return True
        except (FocusHistoryError, OSError, ValueError) as exc:
            self._last_focus_error = '进度暂未保存。' + str(exc)
            return False

    def _focus_retry(self):
        self._finish_focus_if_due()
        # Transfer completion first: it must not clear a newly started session.
        saved = self._flush_focus_pending()
        checkpoint = self._save_focus_checkpoint()
        if saved and checkpoint:
            self._focus_notice = '专注记录与进度已保存。'
        self._render_focus()

    def _focus_tick(self):
        if self.closed:
            return
        try:
            self._finish_focus_if_due()
            if time.monotonic() - self._focus_checkpoint_at >= 10:
                self._flush_focus_pending()
                self._save_focus_checkpoint()
            self._render_focus()
        finally:
            if not self.closed:
                self._focus_job = self.root.after(250, self._focus_tick)

    def _focus_export(self):
        if not self.focus_history:
            messagebox.showerror('无法导出', '专注历史文件不可用，请先检查数据文件。', parent=self.root)
            return
        path = filedialog.asksaveasfilename(parent=self.root, title='导出专注记录', defaultextension='.csv', filetypes=[('CSV 表格', '*.csv')], initialfile='专注记录.csv')
        if path:
            try:
                if Path(path).resolve() == (self._focus_dir / 'focus-session.json').resolve():
                    raise ValueError('导出路径不能覆盖专注恢复文件。')
                self.focus_history.export_csv(path)
                messagebox.showinfo('导出完成', '专注记录已保存。', parent=self.root)
            except (OSError, FocusHistoryError, ValueError) as exc:
                messagebox.showerror('导出失败', str(exc), parent=self.root)

    def show_page(self, key):
        if key not in self.pages:
            key = 'settings' if self.safe_mode else 'home'
        if key in ('home', 'focus', 'transfer') or (key == 'hardware_insights' and not self.safe_mode):
            if self.safe_mode:
                return
            self.active_page = key
            for name, page in self.pages.items():
                if name == key:
                    page.pack(fill='both', expand=True)
                else:
                    page.pack_forget()
            self.crumb.configure(text=TITLES[key])
            for name, button in self.nav.items():
                button.configure(bg=ui.JADE_PALE if name == key else ui.SIDEBAR, fg=ui.JADE_DARK if name == key else ui.INK)
            if key == 'home':
                self._refresh_home()
            elif key == 'focus':
                self._render_focus()
            self.schedule_runtime_theme()
            if not self.background_start or self._startup_complete:
                self.show_main_window()
        else:
            super().show_page(key)

    def close(self, *, private_locked=False):
        # Let the engine refuse closure if a backup/restore cannot be interrupted.
        if not self.safe_mode:
            self._finish_focus_if_due()
            saved = self._flush_focus_pending()
            checkpoint = self._save_focus_checkpoint()
            if not saved or not checkpoint:
                if not messagebox.askyesno('专注进度未保存',
                        '部分专注记录或进度仍未保存。继续退出可能丢失这些内容，确定退出？', parent=self.root):
                    return
        super().close(private_locked=private_locked)
        if self.closed:
            for name in ('performance_page', 'transfer_page'):
                controller = getattr(self, name, None)
                if controller is not None:
                    controller.close()
        if self.closed and self._focus_job:
            try:
                self.root.after_cancel(self._focus_job)
            except tk.TclError:
                pass
            self._focus_job = None
