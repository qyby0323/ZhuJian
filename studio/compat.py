"""Small, documented fixes at the boundary of the recovered UI engine."""
import tkinter as tk


def install():
    import collection_ui
    status_type = collection_ui._InlineStatus
    if getattr(status_type, '_studio_lifecycle_guard', False):
        return
    original_set = status_type.set

    def set_if_alive(self, text, level='normal'):
        # The dashboard rebuild destroys its old labels while a worker result
        # may still be queued. Other live status surfaces still receive it.
        try:
            alive = bool(self.label.winfo_exists())
        except tk.TclError:
            return  # The Tcl interpreter itself has already closed.
        if alive:
            original_set(self, text, level)

    status_type.set = set_if_alive
    status_type._studio_lifecycle_guard = True
