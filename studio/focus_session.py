"""Restart checkpoints and a durable, idempotent queue of completed sessions.

No existing file is reset on corruption. Failed writes leave the new state in
memory for retry and the last complete file on disk. No files are deleted.
"""
from copy import deepcopy
import json
from pathlib import Path

from studio.focus import FocusHistoryError, _atomic_write, _seconds, _timestamp


class FocusSessionStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'focus-session.json'
        self.dirty = False
        self._disk_content = None
        try:
            self._disk_content = self.path.read_text(encoding='utf-8')
            self._state = json.loads(self._disk_content)
            self._validate(self._state)
        except FileNotFoundError:
            self._state = {'schema': 1, 'active': None, 'pending': []}
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            raise FocusHistoryError('专注恢复文件无法读取，原文件已保留。') from exc

    @staticmethod
    def _validate_entry(entry, active=False):
        if not isinstance(entry, dict):
            raise ValueError('无效的专注恢复记录。')
        if not isinstance(entry.get('title'), str) or not entry['title'].strip():
            raise ValueError('缺少专注名称。')
        if not isinstance(entry.get('session_id'), str) or not 1 <= len(entry['session_id']) <= 128:
            raise ValueError('缺少专注标识。')
        duration = _seconds(entry.get('seconds'))
        if active:
            if _seconds(entry.get('remaining')) > duration:
                raise ValueError('剩余时间超出范围。')
        else:
            _timestamp(entry.get('completed_at'))
            if not isinstance(entry.get('completed_at'), str):
                raise ValueError('缺少完成时间。')

    @classmethod
    def _validate(cls, state):
        if not isinstance(state, dict) or type(state.get('schema')) is not int or state['schema'] != 1:
            raise ValueError('不支持的专注恢复格式。')
        if 'active' not in state or not isinstance(state.get('pending'), list):
            raise ValueError('不完整的专注恢复文件。')
        if state['active'] is not None:
            cls._validate_entry(state['active'], active=True)
        ids = set()
        for entry in state['pending']:
            cls._validate_entry(entry)
            if entry['session_id'] in ids:
                raise ValueError('重复的待保存专注。')
            ids.add(entry['session_id'])
        if state['active'] and state['active']['session_id'] in ids:
            raise ValueError('专注状态冲突。')

    @property
    def active(self):
        return deepcopy(self._state['active'])

    @property
    def pending(self):
        return deepcopy(self._state['pending'])

    def persist(self):
        if not self.dirty:
            return
        try:
            try:
                current = self.path.read_text(encoding='utf-8')
            except FileNotFoundError:
                current = None
            if current != self._disk_content:
                raise FocusHistoryError('专注恢复文件已被外部修改，未覆盖原文件。请保留文件后重启检查。')
            content = json.dumps(self._state, ensure_ascii=False, indent=2) + '\n'
            _atomic_write(self.path, content)
            self._disk_content = content
        except UnicodeError as exc:
            raise FocusHistoryError('专注恢复文件编码损坏，未覆盖原文件。') from exc
        except OSError as exc:
            raise FocusHistoryError(f'专注恢复状态暂未保存：{exc}') from exc
        self.dirty = False

    def checkpoint(self, active):
        if active is not None:
            self._validate_entry(active, active=True)
        if active != self._state['active']:
            self._state['active'] = deepcopy(active)
            self.dirty = True
        self.persist()

    def complete(self, entry):
        self._validate_entry(entry)
        existing = next((item for item in self._state['pending']
                         if item['session_id'] == entry['session_id']), None)
        if existing is not None and existing != entry:
            raise FocusHistoryError('专注标识冲突，未覆盖待保存记录。')
        if existing is None:
            self._state['pending'].append(deepcopy(entry))
        active = self._state['active']
        if active is not None and active['session_id'] == entry['session_id']:
            self._state['active'] = None
        self.dirty = True
        self.persist()

    def flush(self, history):
        # Persist the queue before touching history, so a crash between writing
        # history and acknowledging it can safely replay the same session_id.
        self.persist()
        for entry in self.pending:
            history.append(entry['title'], entry['seconds'], entry['completed_at'],
                           session_id=entry['session_id'])
            self._state['pending'].remove(entry)
            self.dirty = True
            self.persist()
