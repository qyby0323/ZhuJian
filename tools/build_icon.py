"""Package the generated artwork into Windows icon sizes, without redrawing it."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from studio.runtime import install
install(ROOT)
from pathlib import Path
ROOT = Path(ROOT)
from PIL import Image

source = ROOT / 'assets' / 'brand' / 'zhujian-source.png'
target = source.with_name('zhujian.ico')
with Image.open(source) as artwork:
    image = artwork.convert('RGBA')
    assert image.width == image.height, 'App icon must be square'
    image.save(target, format='ICO', sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    image.resize((128, 128), Image.Resampling.LANCZOS).save(source.with_name('zhujian-128.png'))
with Image.open(target) as icon:
    assert len(icon.ico.sizes()) == 7
print(target)
