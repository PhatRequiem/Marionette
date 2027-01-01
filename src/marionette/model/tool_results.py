"""Interpret explicit tool contracts for diagnostics and model feedback."""
import json

from marionette.tools.registry import REGISTRY

UNVERIFIED = 'Returned (unverified)'
STATUS_LABELS = {
    'ok': 'Success', 'partial': 'Partial', 'unavailable': 'Unavailable',
    'no_matches': 'No matches', 'error': 'Failed',
}


def as_object(value: object) -> dict:
    """Unstructured tool output cannot establish a successful result."""
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def result_json(data: dict) -> str:
    """Keep markup from condensed tool output literal in the model template."""
    return json.dumps(data, ensure_ascii=False).replace('<', r'\u003c')


def tool_action(name: str, arguments: object) -> str | None:
    """Only expose known operation labels, never argument contents."""
    args = as_object(arguments)
    spec = REGISTRY.get(name)
    if spec is None or spec.action is None:
        return None
    key, allowed = spec.action
    value = args.get(key)
    return value if isinstance(value, str) and value in allowed else None


def tool_outcome(name: str, result: object) -> str:
    """Summarize explicit tool contracts; an arbitrary return is not success."""
    if isinstance(result, str) and result.startswith(f'An error occurred when calling tool `{name}`:\n'):
        return 'Failed'
    spec = REGISTRY.get(name)
    data = as_object(result)
    if spec is None:
        return UNVERIFIED
    if spec.status_result:
        status = data.get('status')
        return STATUS_LABELS.get(status, UNVERIFIED) if isinstance(status, str) else UNVERIFIED
    if data.get('success') is True:
        if spec.writes and data.get('changed') is False:
            return 'Unchanged'
        return 'Success'
    if data.get('success') is False:
        return 'Failed'
    return UNVERIFIED


def write_feedback(name: str, result: object, *, pad_updates: int = 0) -> str:
    """Give the model a verdict for this call, separate from any returned current state."""
    data = as_object(result)
    if data.get('success') is False:
        verdict = 'rejected'
        if name == 'update_contact_notes' and data.get('already_present') is True:
            report = 'Already in notes. No new save. Do not retry or claim a new save.'
        else:
            report = 'Do not claim this change. If requested, explain the failure unless resolved.'
    elif data.get('success') is True and data.get('changed') is False:
        verdict, report = 'unchanged', 'Already current. No new change or revision.'
    elif data.get('success') is True and data.get('changed') is True:
        verdict = 'changed'
        report = {
            'update_scratchpad': ('Your personal scratchpad changed. It is saved and shared across contacts.'
                                  if data.get('scope') == 'personal' else
                                  'Only this sender’s saved scratchpad changed.'),
            'update_contact_notes': 'Only this sender’s notes changed. This cannot change the shared soul or skills.',
            'update_soul': 'Shared identity updated. This does not edit sender notes.',
            'manage_skill': 'Private procedure updated. This does not grant new tool access.',
        }.get(name, 'Only this change is confirmed.')
    else:
        verdict, report = 'unverified', 'No confirmation. Verify current state before retrying.'
    if name == 'update_scratchpad' and pad_updates > 1:
        report += (f' {pad_updates} scratchpad updates without using another kind of tool. '
                   'Rewriting a plan supplies no new evidence. Return to the original question. '
                   'If the available evidence resolves it, give the answer. Otherwise pursue the missing fact.')
    return json.dumps({**data, 'write_outcome': verdict, 'reporting': report}, ensure_ascii=False)
