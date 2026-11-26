"""Visible product identity; legacy data and instance identifiers stay stable."""
from pathlib import Path

NAME = '竹间'
TITLE = '竹间 · 日用工作台'
TAGLINE = '竹 间 一 隅   ·   安 放 日 常'
ASSETS = Path(__file__).resolve().parents[1] / 'assets' / 'brand'
ICON = ASSETS / 'zhujian.ico'
TRAY_ICON = ASSETS / 'zhujian-128.png'


def install(ui_module):
    if ICON.is_file():
        ui_module.ICON = ICON
    if TRAY_ICON.is_file():
        ui_module.TRAY_ICON = TRAY_ICON
    original = getattr(ui_module, 'TrayController', None)
    if original is not None and not getattr(original, '_zhujian_brand', False):
        class BrandedTray(original):
            _zhujian_brand = True

            def __init__(self, root, icon_path, **kwargs):
                if kwargs.get('title', '众妙之门') == '众妙之门':
                    kwargs['title'] = NAME
                super().__init__(root, icon_path, **kwargs)

        ui_module.TrayController = BrandedTray
