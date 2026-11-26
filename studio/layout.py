"""Targeted responsive layouts for stable recovered-engine controls.

The recovered planner creates its five action buttons once in
MediaPlannerController._build_planner_page. refresh_planner and
_render_plan_detail update only the tree, listbox and labels, so replacing the
geometry manager of this specific row does not conflict with later refreshes.
"""
import tkinter as tk
from tkinter import ttk


PLANNER_ACTIONS = ('完成/重开', '添加子任务', '推迟一天', '编辑', '删除')


class _ActionRow:
    def __init__(self, frame, buttons):
        self.frame = frame
        self.buttons = tuple(buttons)
        self.columns = None
        self._busy = False
        self.paned = frame.master.master
        if isinstance(self.paned, tk.PanedWindow) and len(self.paned.panes()) == 2:
            self.paned.bind('<Configure>', self._resize_panes, add='+')
            self.paned.after_idle(self._resize_panes)
        # Pack the action area before the expanding detail list. Otherwise the
        # list's requested height can consume the space reserved for wrapped
        # rows in short windows, even when the row itself requests more height.
        siblings = [child for child in frame.master.pack_slaves() if child is not frame]
        if siblings:
            frame.pack_configure(side='bottom', fill='x', before=siblings[0])
        for button in self.buttons:
            button.pack_forget()
        frame.bind('<Configure>', self.reflow, add='+')
        frame.after_idle(self.reflow)

    def _resize_panes(self, event=None):
        # The original 620 + 300 pixel pane minima exceed a 980px window's
        # workspace after the sidebar. Bound both minima to the actual width.
        available = max(1, self.paned.winfo_width() - 8)
        left, right = self.paned.panes()
        self.paned.paneconfigure(left, minsize=min(620, max(220, int(available * .54))))
        self.paned.paneconfigure(right, minsize=min(300, max(210, int(available * .40))))

    def reflow(self, event=None):
        if self._busy:
            return
        try:
            if not self.frame.winfo_exists():
                return
            available = self.frame.winfo_width()
            if available <= 1:
                return  # The page will configure when it becomes visible.
            cell = max(button.winfo_reqwidth() for button in self.buttons) + 5
            columns = max(1, min(len(self.buttons), available // cell))
            if columns == self.columns:
                return
            self._busy = True
            self.columns = columns
            for index in range(len(self.buttons)):
                self.frame.columnconfigure(index, weight=1 if index < columns else 0,
                                           uniform='planner-actions' if index < columns else '')
            for index, button in enumerate(self.buttons):
                button.grid(row=index // columns, column=index % columns,
                            sticky='ew', padx=(0, 5), pady=3)
        except tk.TclError:
            # A queued initial configure may arrive after the app closes.
            try:
                alive = bool(self.frame.winfo_exists())
            except tk.TclError:
                alive = False
            if alive:
                raise
        finally:
            self._busy = False


def install_planner_actions(app):
    """Wrap only the planner's known action row; preserve all five commands.

    Returns the row controller for diagnostics, or None when this page is not
    built (for example in safe mode). Repeated calls are harmless.
    """
    page = app.pages.get('planner_plus')
    if page is None:
        return None
    stack = [page]
    while stack:
        frame = stack.pop()
        children = frame.winfo_children()
        if (len(children) == len(PLANNER_ACTIONS)
                and all(isinstance(child, (tk.Button, ttk.Button)) for child in children)
                and tuple(child.cget('text') for child in children) == PLANNER_ACTIONS):
            installed = getattr(frame, '_studio_action_row', None)
            if installed is not None:
                return installed
            # Refuse to repurpose an unexpected layout in a different engine.
            if any(child.winfo_manager() != 'pack' for child in children):
                return None
            installed = _ActionRow(frame, children)
            frame._studio_action_row = installed
            return installed
        stack.extend(children)
    return None
