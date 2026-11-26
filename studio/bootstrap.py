"""Early startup support using only Python's embedded base library.

This module must remain usable before the recovered archive is mounted.
It never opens a business data store and never deletes test or log files.
"""
import os
import sys


LAUNCHER_NAMES = ('竹间.exe', '竹间-隔离预览.exe',
                  '众妙之门-重构版.exe', '清竹笺-隔离预览.exe')


def launcher_executable(root, executable):
    """Keep recognized entry points so engine restarts retain preview isolation."""
    if os.path.basename(executable).casefold() in {name.casefold() for name in LAUNCHER_NAMES}:
        return executable
    return os.path.join(root, '竹间.exe')


def preview_restart_command(command_and_directory):
    """Legacy safe-mode restarts discard CLI flags; retain explicit isolation."""
    command, directory = command_and_directory
    command = list(command)
    if '--demo' not in command:
        command.append('--demo')
    return command, directory


def parse_arguments(arguments):
    """Consume only our preview switches; preserve all engine arguments."""
    remaining = list(arguments)
    demo = '--demo' in remaining
    seconds = None
    if remaining.count('--demo-autoclose') > 1:
        raise ValueError('--demo-autoclose 不能重复指定。')
    if '--demo-autoclose' in remaining:
        index = remaining.index('--demo-autoclose')
        if not demo or index + 1 >= len(remaining):
            raise ValueError('--demo-autoclose 需要同时指定 --demo 和秒数。')
        try:
            seconds = int(remaining[index + 1])
        except ValueError:
            raise ValueError('--demo-autoclose 秒数必须为 1 到 120。') from None
        if not 1 <= seconds <= 120:
            raise ValueError('--demo-autoclose 秒数必须为 1 到 120。')
        del remaining[index:index + 2]
    remaining = [argument for argument in remaining if argument != '--demo']
    return demo, seconds, remaining


def _temporary_roots():
    # Avoid importing tempfile before the archive has supplied its dependencies.
    values = [os.environ.get(name) for name in ('TEMP', 'TMP', 'LOCALAPPDATA')]
    return [value for value in values if value and os.path.isabs(value)]


def open_log(root, prefix, *, demo=False):
    """Try the portable folder, then per-user logs or isolated preview logs."""
    candidates = [os.path.join(root, 'recovery', 'logs')]
    if not demo and os.environ.get('LOCALAPPDATA'):
        candidates.append(os.path.join(os.environ['LOCALAPPDATA'], '众妙之门', 'logs'))
    candidates += [os.path.join(base, 'ZmgStudioPreview' if demo else 'ZmgStudio', 'logs')
                   for base in _temporary_roots()]
    last_error = None
    for directory in dict.fromkeys(candidates):
        try:
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, prefix + '-' + str(os.getpid()) + '.log')
            return path, open(path, 'a', encoding='utf-8', buffering=1)
        except OSError as exc:
            last_error = exc
    raise OSError('所有启动日志路径均不可写。') from last_error


def prepare_preview(root):
    """Provision a new empty profile before any recovered module is imported."""
    unique = os.urandom(12).hex()
    candidates = [os.path.join(root, 'recovery', 'demo', unique)]
    candidates += [os.path.join(base, 'ZmgStudioPreview', unique) for base in _temporary_roots()]
    last_error = None
    for directory in dict.fromkeys(candidates):
        try:
            locations = [(name, os.path.join(directory, subdir)) for name, subdir in (
                ('LOCALAPPDATA', 'local'), ('APPDATA', 'roaming'),
                ('USERPROFILE', 'profile'), ('HOME', 'profile'))]
            for _name, location in locations:
                os.makedirs(location, exist_ok=True)
            # Native file pickers resolve these known folders even in a fresh
            # preview profile. Missing Desktop produces a modal shell error.
            for folder in ('Desktop', 'Documents', 'Downloads', 'Pictures', 'Music', 'Videos'):
                os.makedirs(os.path.join(directory, 'profile', folder), exist_ok=True)
            os.makedirs(os.path.join(directory, 'profile', 'Documents', '众妙之门收藏'), exist_ok=True)
        except OSError as exc:
            last_error = exc
            continue
        # Do not partially redirect the process if provisioning failed.
        os.environ.update(locations)
        return directory
    raise OSError('无法建立隔离预览目录；未打开个人数据。') from last_error


def configure_streams(root, *, demo=False):
    """Windowed CPython has None standard streams; supply safe file handles."""
    log_path = None
    if sys.stdout is None:
        sys.stdout = sys.__stdout__ = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        try:
            log_path, stream = open_log(root, 'native-stderr', demo=demo)
        except OSError:
            # Lack of diagnostic storage must not crash an otherwise usable app.
            stream = open(os.devnull, 'w', encoding='utf-8')
        sys.stderr = sys.__stderr__ = stream
    if sys.stdin is None:
        sys.stdin = sys.__stdin__ = open(os.devnull, 'r', encoding='utf-8')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    return log_path


def diagnose(root, error_info, *, demo=False):
    """Return a visible diagnostic even if archive loading or log writing fails."""
    error_type, error_value, error_tb = error_info
    detail = error_type.__name__ + ': ' + str(error_value)
    try:
        path, stream = open_log(root, 'startup', demo=demo)
        with stream:
            try:
                import traceback
                traceback.print_exception(error_type, error_value, error_tb, file=stream)
            except Exception:
                stream.write(detail + '\n')
        message = '竹间启动未完成，诊断记录已保存：\n' + path + '\n\n' + detail
    except OSError:
        message = '竹间启动未完成，且无法写入诊断记录：\n' + detail
    # The native GUI launcher displays this once, including failures occurring
    # before ctypes/Tk can be imported. A terminal run receives stderr instead.
    os.environ['ZMG_STUDIO_DIAGNOSTIC'] = message
    try:
        if sys.stderr is not None:
            sys.stderr.write(message + '\n')
    except (OSError, ValueError):
        pass
    return message
