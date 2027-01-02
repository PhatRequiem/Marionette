"""Interpret explicit tool contracts for diagnostics and model feedback."""
import json

from marionette.tools.registry import REGISTRY, WRITE_TOOLS

UNVERIFIED = 'Returned (unverified)'
STATUS_LABELS = {
    'ok': 'Success', 'partial': 'Partial', 'unavailable': 'Unavailable',
    'no_matches': 'No matches', 'error': 'Failed',
}

# Only fixed contract errors can become reasons. Never copy arbitrary exception text.
REASONS = {
    'Missing or stale revision. Read the current skill first.': 'missing_or_stale_revision',
    'Patch must match exactly one span.': 'patch_match_count',
    'Edit with content or patch with old_text and new_text.': 'invalid_edit_fields',
    'Skill already exists. Read before editing.': 'already_exists',
    'Skill not found.': 'skill_not_found',
    'Check the required fields, types and allowed arguments.': 'invalid_arguments',
    'Check required fields and allowed scratchpad scopes.': 'invalid_arguments',
    'Access Denied': 'access_denied',
    'Already applied this turn. No new write.': 'already_applied',
    'Contact notes changed since they were supplied. Use the current notes and retry.': 'state_changed',
    'Soul changed; use the returned current state and retry.': 'state_changed',
}
SAFE_REASONS = frozenset(REASONS.values()) | {
    'revision_mismatch', 'revision_missing', 'source_blocked', 'already_present',
}


def as_object(value: object) -> dict:
    """Unstructured tool output cannot establish a successful result."""
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (ValueError, RecursionError):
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


class ToolEvidence:
    """Correlate calls in one turn without recording skill names, revision values or payloads."""

    def __init__(self):
        self.targets = {}
        self.written = {}

    def facts(self, name: str, arguments: object, result: object, number: int) -> dict:
        data = as_object(result)
        facts = {'outcome': tool_outcome(name, result)}
        if facts['outcome'] == 'Failed':
            error = data.get('error')
            if isinstance(error, str) and error in REASONS:
                facts['reason'] = REASONS[error]
            elif name == 'update_contact_notes' and data.get('source_blocked') is True:
                facts['reason'] = 'source_blocked'
            elif name == 'update_contact_notes' and data.get('already_present') is True:
                facts['reason'] = 'already_present'
        if name in WRITE_TOOLS and data.get('success') is True and type(data.get('changed')) is bool:
            facts['changed'] = data['changed']
        if name == 'update_scratchpad':
            scope = as_object(arguments).get('scope', 'contact')
            if scope in ('contact', 'personal'):
                facts['pad_scope'] = scope
        if name not in ('manage_skill', 'read_skill'):
            return facts
        args = as_object(arguments)
        if name == 'manage_skill' and facts.get('reason') == 'missing_or_stale_revision':
            if 'revision' not in args:
                facts['reason'] = 'revision_missing'
            elif type(args['revision']) is int:
                facts['reason'] = 'revision_mismatch'
        target = args.get('name')
        if not isinstance(target, str) or not target:
            return facts
        facts['skill_number'] = self.targets.setdefault(target, len(self.targets) + 1)
        revision = data.get('revision')
        if data.get('success') is True and data.get('name') == target and type(revision) is int:
            if name == 'manage_skill' and facts.get('changed'):
                self.written[target] = (revision, number)
            elif name == 'read_skill' and 'revision' not in args:
                facts['current_read'] = True
                saved, tool = self.written.get(target, (None, None))
                if saved == revision:
                    facts['read_back_tool'] = tool
        return facts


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
