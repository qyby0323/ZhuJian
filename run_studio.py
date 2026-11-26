"""Portable entry point. ``--demo`` never opens the personal data directory.

``--demo-autoclose SECONDS`` is an integration-test aid, valid only with --demo.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
sys.frozen = True
from studio.bootstrap import launcher_executable
sys.executable = launcher_executable(ROOT, sys.executable)

demo = '--demo' in sys.argv
autoclose_seconds = None
demo_root = None
STDERR_LOG = None


def initialize():
    global demo, autoclose_seconds, demo_root, STDERR_LOG
    from studio.bootstrap import parse_arguments, prepare_preview, configure_streams
    demo, autoclose_seconds, remaining = parse_arguments(sys.argv)
    if demo:
        demo_root = prepare_preview(ROOT)
    sys.argv[:] = remaining
    STDERR_LOG = configure_streams(ROOT, demo=demo)

def run():
    from studio.runtime import install
    install(ROOT)
    if demo:
        from settings import SETTINGS, DEFAULT_SETTINGS
        modules = {key: key in ('music', 'search_index', 'convenience_center') for key in DEFAULT_SETTINGS['modules']}
        SETTINGS.update({'modules': modules, 'close_to_tray': False, 'show_hardware_overlay': False})
        import single_instance
        original_instance = single_instance.SingleInstance
        single_instance.SingleInstance = lambda: original_instance('Local\\ZmgStudioDemo-' + os.path.basename(demo_root), 'Local\\ZmgStudioDemoEvent-' + os.path.basename(demo_root))
        from core import NOTES, PLANS
        from datetime import date
        PLANS.add(date.today(), '梳理本周的阅读与学习计划', '09:30', priority='high')
        PLANS.add(date.today(), '整理灵感，留住今天的新想法', '14:00')
        finished = PLANS.add(date.today(), '为自己留一段安静的时间', '08:00')
        PLANS.set_completed(finished['id'], True)
        NOTES.add_quick('少一些匆忙，多一些专注。\n把零散的想法收好，让每一天都有迹可循。')
    import ui
    from studio.app import StudioApp
    if demo:
        class DemoApp(StudioApp):
            def __init__(self, *args, **kwargs):
                kwargs.update(enable_hotkey=False, enable_tray=False,
                              show_default_squares=False)
                super().__init__(*args, **kwargs)
                import json
                import main
                self._demo_report = {'pid': os.getpid(), 'status': 'ready',
                          'title': self.root.title(), 'executable': sys.executable,
                          'restart_command': main.safe_mode_restart_command()[0],
                          'pages': sorted(self.pages), 'data_root': demo_root,
                          'tray': self.tray is not None,
                          'standard_streams': all(s is not None for s in (sys.stdin, sys.stdout, sys.stderr)),
                          'stderr_log': STDERR_LOG,
                          'service_errors': []}
                original_error = getattr(self.collection, '_show_error', None)
                if callable(original_error):
                    def record_error(title, error):
                        self._demo_report['service_errors'].append({
                            'title': str(title), 'type': type(error).__name__, 'detail': str(error)})
                        original_error(title, error)
                    self.collection._show_error = record_error
                with open(os.path.join(demo_root, 'startup-report.json'), 'w', encoding='utf-8') as stream:
                    json.dump(self._demo_report, stream, ensure_ascii=False, indent=2)
                if autoclose_seconds is not None:
                    self.root.after(autoclose_seconds * 1000, self.request_close)

            def close(self, *, private_locked=False):
                super().close(private_locked=private_locked)
                if self.closed:
                    import json
                    with open(os.path.join(demo_root, 'startup-report.json'), 'w', encoding='utf-8') as stream:
                        json.dump(self._demo_report, stream, ensure_ascii=False, indent=2)
                    with open(os.path.join(demo_root, 'closed.txt'), 'w', encoding='utf-8') as stream:
                        stream.write('clean')

        ui.WonderGateApp = DemoApp
    else:
        ui.WonderGateApp = StudioApp
    import main
    if demo:
        from studio.bootstrap import preview_restart_command
        original_restart_command = main.safe_mode_restart_command
        main.safe_mode_restart_command = lambda: preview_restart_command(original_restart_command())
    main.main()


if __name__ == '__main__':
    try:
        initialize()
        run()
    except Exception:
        # This also covers archive loading; traceback itself may be unavailable
        # when the recovered archive is missing or damaged.
        from studio.bootstrap import diagnose
        diagnose(ROOT, sys.exc_info(), demo=demo)
        raise SystemExit(1)
