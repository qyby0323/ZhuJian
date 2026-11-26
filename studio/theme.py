"""Shared colors; legacy widgets participate in the same runtime theme."""
import ui_preferences

HERO = '#E5ECD9'
HERO_TEXT = '#344D35'
HERO_MUTED = '#758466'
BAMBOO = '#9CAB87'
SEAL = '#A75E4F'
BUTTON_TEXT = '#FAF9ED'


def install_palette():
    ui_preferences.LIGHT_COLORS.update({
        '#FBFCF8': '#F5F3EB', '#F0F6F1': '#EAF0E3',
        '#F6F9F5': '#F0F2E7', '#FFFFFF': '#FFFEF8', '#35443D': '#334936',
        '#839088': '#69765F', '#789583': '#76915C',
        '#5F7868': '#4C6B3F', '#E7F0EA': '#DAE5CC',
        '#DDE7DF': '#D4DDC7', '#EDF2EE': '#EDF0E2',
        '#FFFDF4': '#FCF8E9', '#FFFDF6': '#FCF8E9', '#FBF5E7': '#F5EFD9',
        '#DED3BD': '#D8CCAC', '#ECE3D2': '#E8E0CB', '#4B4A42': '#4C503E',
        '#B98970': '#AE8360', '#A45F5F': '#AB6154', HERO: HERO,
        HERO_TEXT: HERO_TEXT, HERO_MUTED: HERO_MUTED, BAMBOO: BAMBOO,
        SEAL: SEAL, BUTTON_TEXT: BUTTON_TEXT,
    })
    ui_preferences.NIGHT_COLORS.update({
        HERO: '#26372A', HERO_TEXT: '#E5EBD7', HERO_MUTED: '#B2BDA1',
        BAMBOO: '#607450', SEAL: '#CE9481', BUTTON_TEXT: '#18251B',
    })


def tune_styles(app):
    from tkinter import ttk, font
    available = set(font.families(app.root))
    app.paper_font = next((name for name in ('KaiTi', '楷体', 'STKaiti', 'SimSun') if name in available), 'Microsoft YaHei UI')
    app.body_font = ('Microsoft YaHei UI', 10)
    app.small_font = ('Microsoft YaHei UI', 9)
    app.title_font = (app.paper_font, 28)
    app.section_font = (app.paper_font, 16, 'bold')
    app.brand_font = (app.paper_font, 24)
    app.metric_font = ('Georgia', 29)
    style = ttk.Style(app.root)
    style.configure('Treeview', rowheight=34, font=app.body_font)
    style.configure('Treeview.Heading', font=('Microsoft YaHei UI', 10, 'bold'), padding=9)
    style.configure('TButton', padding=(12, 7))
    style.configure('TEntry', padding=7)
    style.configure('TCombobox', padding=6)


def apply_controls(app):
    """Style both new and recovered ttk controls on every theme transition."""
    from tkinter import ttk
    colors = app.runtime_theme.colors
    bg, paper, ink = colors['#FBFCF8'], colors['#FFFFFF'], colors['#35443D']
    edge, accent, selected = colors['#DDE7DF'], colors['#5F7868'], colors['#E7F0EA']
    style = ttk.Style(app.root)
    if style.theme_use() != 'clam':
        style.theme_use('clam')
    style.configure('.', font=app.body_font, background=bg, foreground=ink,
                    bordercolor=edge, lightcolor=edge, darkcolor=edge, troughcolor=bg)
    for name in ('Treeview', 'Gate.Treeview'):
        style.configure(name, background=paper, fieldbackground=paper, foreground=ink,
                        rowheight=34, borderwidth=0, font=app.body_font)
        style.map(name, background=[('selected', selected)], foreground=[('selected', ink)])
    for name in ('Treeview.Heading', 'Gate.Treeview.Heading'):
        style.configure(name, background=bg, foreground=accent, relief='flat',
                        font=('Microsoft YaHei UI', 10, 'bold'), padding=(10, 9))
    style.configure('TEntry', fieldbackground=paper, foreground=ink, insertcolor=ink,
                    padding=7, bordercolor=edge, lightcolor=edge, darkcolor=edge)
    style.map('TEntry', bordercolor=[('focus', accent)])
    style.configure('TCombobox', fieldbackground=paper, foreground=ink, padding=6, arrowcolor=accent)
    style.map('TCombobox', fieldbackground=[('readonly', paper)], foreground=[('readonly', ink)])
    style.configure('TButton', padding=(12, 7), background=paper, foreground=accent, relief='flat')
    style.map('TButton', background=[('active', selected), ('pressed', selected)])
    style.configure('TNotebook', background=bg, borderwidth=0)
    style.configure('TNotebook.Tab', background=bg, padding=(17, 10), foreground=ink)
    style.map('TNotebook.Tab', background=[('selected', selected)])
    style.configure('Vertical.TScrollbar', background=edge, arrowcolor=accent, borderwidth=0, width=10)
    style.configure('Horizontal.TProgressbar', background=accent, troughcolor=selected, borderwidth=0)
