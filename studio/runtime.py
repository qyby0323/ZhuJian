"""Read-only loader for the original, recovered CPython 3.13 archive.

This compatibility layer deliberately does not claim to restore Python sources.
New development lives in studio/; the original business modules remain bytecode.
"""
import sys
import os
import marshal
import zlib
import _frozen_importlib
import _frozen_importlib_external


MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_MODULE_BYTES = 32 * 1024 * 1024


def validate_archive(data, expected_magic=None):
    """Validate the header and basic-type TOC before decoding any code object."""
    if expected_magic is None:
        expected_magic = _frozen_importlib_external.MAGIC_NUMBER
    if len(data) < 12 or len(data) > MAX_ARCHIVE_BYTES or data[:4] != b'PYZ\x00':
        raise RuntimeError('Invalid recovered archive header or size')
    if data[4:8] != expected_magic:
        raise RuntimeError('Recovered bytecode does not match this Python runtime')
    toc_position = int.from_bytes(data[8:12], 'big')
    if not 12 <= toc_position < len(data):
        raise RuntimeError('Invalid recovered archive table bounds')
    try:
        if sys.version_info >= (3, 13):
            toc = marshal.loads(data[toc_position:], allow_code=False)
        else:
            # Allows validation-only tests under 3.12; install() still requires 3.13.
            toc = marshal.loads(data[toc_position:])
    except (ValueError, EOFError, TypeError) as error:
        raise RuntimeError('Unreadable recovered archive table') from error
    if isinstance(toc, dict):
        toc = list(toc.items())
    if not isinstance(toc, list) or len(toc) > 10000:
        raise RuntimeError('Invalid recovered archive table format')
    validated = {}
    for item in toc:
        if not isinstance(item, tuple) or len(item) != 2:
            raise RuntimeError('Invalid recovered archive module entry')
        name, record = item
        if (not isinstance(name, str) or name in validated
                or not all(part.isidentifier() for part in name.split('.'))):
            raise RuntimeError('Invalid or duplicate recovered module name')
        if (not isinstance(record, tuple) or len(record) != 3
                or not all(type(value) is int for value in record)):
            raise RuntimeError('Invalid recovered module metadata')
        kind, position, length = record
        if (kind not in (0, 1, 2, 3) or position < 0 or length < 0
                or position + length > toc_position
                or (kind in (0, 1) and (position < 12 or length == 0))):
            raise RuntimeError('Invalid recovered module bounds: ' + name)
        validated[name] = record
    return validated


class ArchiveLoader:
    def __init__(self, data, toc, root):
        self.data, self.toc, self.root = data, dict(toc), root

    def find_spec(self, fullname, path=None, target=None):
        item = self.toc.get(fullname)
        if item is None or item[0] == 2:
            return None
        return _frozen_importlib.spec_from_loader(fullname, self, is_package=item[0] in (1, 3))

    def create_module(self, spec):
        return None

    def get_code(self, fullname):
        kind, position, length = self.toc[fullname]
        if kind == 3:
            return None
        try:
            inflater = zlib.decompressobj()
            raw = inflater.decompress(self.data[position:position + length], MAX_MODULE_BYTES + 1)
            if (len(raw) > MAX_MODULE_BYTES or inflater.unconsumed_tail
                    or not inflater.eof or inflater.unused_data):
                raise ValueError('Invalid compressed module')
            code = marshal.loads(raw)
            if not isinstance(code, type((lambda: None).__code__)):
                raise ValueError('Module does not contain a code object')
            return code
        except (ValueError, EOFError, TypeError, zlib.error) as error:
            raise ImportError('Cannot read recovered module: ' + fullname) from error

    def get_filename(self, fullname):
        suffix = '/__init__.pyc' if self.toc[fullname][0] in (1, 3) else '.pyc'
        return os.path.join(self.root, fullname.replace('.', '/') + suffix)

    def exec_module(self, module):
        module.__file__ = self.get_filename(module.__name__)
        if module.__spec__.submodule_search_locations is not None:
            module.__path__ = [os.path.dirname(module.__file__)]
        code = self.get_code(module.__name__)
        if code is not None:
            exec(code, module.__dict__)


def install(project_root):
    if sys.version_info[:2] != (3, 13):
        raise RuntimeError('The recovered engine requires bundled Python 3.13.')
    archive = os.path.join(project_root, 'recovery', 'PYZ.pyz')
    with open(archive, 'rb') as stream:
        data = stream.read(MAX_ARCHIVE_BYTES + 1)
    toc = validate_archive(data)
    loader = ArchiveLoader(data, toc, os.path.join(project_root, '_internal'))
    # Frozen distributions contain native-extension directories without .py
    # files; claim their packages before PathFinder treats them as namespaces.
    sys.meta_path.insert(2, loader)
    # PyInstaller places struct outside PYZ because its own bootstrap needs it.
    if 'struct' not in sys.modules:
        with open(os.path.join(project_root, 'recovery', 'carchive', 'struct.marshal'), 'rb') as stream:
            spec = _frozen_importlib.ModuleSpec('struct', loader)
            module = _frozen_importlib.module_from_spec(spec)
            sys.modules['struct'] = module
            exec(marshal.loads(stream.read()), module.__dict__)
    sys._MEIPASS = os.path.join(project_root, '_internal')
    os.environ['TCL_LIBRARY'] = os.path.join(sys._MEIPASS, '_tcl_data')
    os.environ['TK_LIBRARY'] = os.path.join(sys._MEIPASS, '_tk_data')
    return loader
