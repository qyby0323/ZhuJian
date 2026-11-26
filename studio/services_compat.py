"""Narrow, editable fixes at recovered business-service boundaries."""
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import wraps
import json


def _plan_signature(task):
    """Only skip an existing plan when every imported, stored field matches.

    Ignore local IDs, device clocks and generated timestamps. Count equal plans
    instead of using a set so distinct events with identical content remain
    distinct when first imported.
    """
    return json.dumps({
        'title': task.get('title', ''),
        'day': str(task.get('day', '')),
        'time': task.get('time', task.get('planned_time', '')),
        'priority': task.get('priority', 'normal'),
        'reminder_at': task.get('reminder_at', ''),
        'recurrence': task.get('recurrence', {}),
        'completed': bool(task.get('completed', False)),
    }, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _deduplicate(store, result):
    from planner_calendar import IcsIssue
    existing = Counter(_plan_signature(task) for task in store.all(include_completed=True))
    accepted = []
    skipped = 0
    for draft in result.tasks:
        incoming = draft.as_add_kwargs()
        incoming['completed'] = draft.completed
        signature = _plan_signature(incoming)
        if existing[signature] > 0:
            existing[signature] -= 1
            skipped += 1
        else:
            accepted.append(draft)
    issues = result.issues
    if skipped:
        issues += (IcsIssue('info',
            f'已跳过 {skipped} 项与现有计划内容完全相同的事件（包括手工建立的相同计划）。', None, 'UID'),)
    return replace(result, tasks=tuple(accepted), skipped_count=result.skipped_count + skipped, issues=issues)


def install():
    """Apply idempotently before constructing the legacy UI controllers."""
    import planner_calendar
    original = planner_calendar.apply_ics_import
    if getattr(original, '_studio_content_dedup', False):
        return

    @dataclass(frozen=True)
    class ReviewedImport(planner_calendar.IcsImportResult):
        # Keep the unfiltered import for the final recheck. Filtering an already
        # filtered multiset twice could wrongly remove a legitimate second copy.
        original_result: object = field(default=None, repr=False, compare=False)

    @wraps(original)
    def apply_ics_import(store, result):
        unfiltered = result.original_result if isinstance(result, ReviewedImport) else result
        filtered = _deduplicate(store, unfiltered)
        report = original(store, filtered)
        # Replace the legacy implementation note with user-facing behavior.
        issues = tuple(issue for issue in report.issues
                       if issue.message != '当前计划库不保存来源 UID；重复导入前应由 UI 使用 stable_id 去重')
        return replace(report, issues=issues)

    apply_ics_import._studio_content_dedup = True
    planner_calendar.apply_ics_import = apply_ics_import
    # This module imports the function by name; update that bound reference too.
    import media_planner_ui
    media_planner_ui.apply_ics_import = apply_ics_import
    original_load = media_planner_ui.MediaPlannerController.load_plans_ics

    @wraps(original_load)
    def load_plans_ics(controller, path):
        unfiltered = original_load(controller, path)
        result = _deduplicate(controller.plans, unfiltered)
        issue = planner_calendar.IcsIssue('info',
            '按计划内容去重；内容变更的事件将新建计划，已有计划不会修改。这是导入操作，不是日历同步。',
            None, 'UID')
        return ReviewedImport(result.calendar_name, result.tasks, result.issues + (issue,),
                              result.event_count, result.skipped_count, unfiltered)

    media_planner_ui.MediaPlannerController.load_plans_ics = load_plans_ics
