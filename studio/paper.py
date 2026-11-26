"""Small native drawing primitives for the bamboo-paper visual language."""
import math
import tkinter as tk
from studio import theme


class Bamboo(tk.Canvas):
    def __init__(self, parent, **kwargs):
        self.color = lambda value: value
        super().__init__(parent, bg=theme.HERO, highlightthickness=0, bd=0, **kwargs)
        self.bind('<Configure>', self._draw)

    def _draw(self, event=None):
        self.delete('bamboo')
        width, height = self.winfo_width(), self.winfo_height()
        # Deterministic strokes; all marks are decoration, never hit targets.
        for base, lean, shade in ((.42, .12, theme.BAMBOO), (.72, -.06, theme.HERO_MUTED), (.91, -.16, theme.BAMBOO)):
            shade = self.color(shade)
            bottom = width * base
            for j in range(5):
                y1, y2 = height-j*49, height-(j+1)*49+3
                x1, x2 = bottom+(height-y1)*lean, bottom+(height-y2)*lean
                self.create_line(x1, y1, x2, y2, fill=shade, width=3, tags='bamboo')
                self.create_line(x2-5, y2-2, x2+5, y2-2, fill=shade, width=1, tags='bamboo')
                if j in (1, 3):
                    direction = -1 if j == 3 else 1
                    endx, endy = x2+direction*69, y2-29
                    self.create_line(x2, y2, endx, endy, fill=shade, width=1, smooth=True, tags='bamboo')
                    for n in range(1, 5):
                        bx, by = x2+direction*n*13, y2-n*6
                        for sign in (-1, 1):
                            tipx, tipy = bx+direction*28, by+sign*25-9
                            self.create_polygon(bx, by, bx+direction*14-3, by+sign*9-7,
                                                tipx, tipy, bx+direction*14+3, by+sign*9-2,
                                                fill=shade, outline='', smooth=True, tags='bamboo')


class PaperScroll(tk.Frame):
    """A page scrolls only when its content exceeds the available window."""
    def __init__(self, parent, background):
        super().__init__(parent, bg=background)
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0)
        bar = tk.Scrollbar(self, orient='vertical', command=self.canvas.yview, width=9,
                           bd=0, highlightthickness=0)
        bar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.configure(yscrollcommand=bar.set)
        self.body = tk.Frame(self.canvas, bg=background)
        self.item = self.canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.body.bind('<Configure>', self._content_size)
        self.canvas.bind('<Configure>', self._viewport_size)
        self.bind_all('<MouseWheel>', self._wheel, add='+')

    def _content_size(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _viewport_size(self, event):
        self.canvas.itemconfigure(self.item, width=event.width)
        self._content_size()

    def _wheel(self, event):
        current = event.widget
        while current is not None:
            if current == self:
                if self.body.winfo_height() > self.canvas.winfo_height():
                    self.canvas.yview_scroll(-int(event.delta/120), 'units')
                    return 'break'
                return None
            current = getattr(current, 'master', None)
