"""Summarize retained tool results for one message without exposing arguments or error text."""
from collections import Counter, defaultdict
from dataclasses import dataclass

from marionette.model.tool_results import SAFE_REASONS
from marionette.tools.registry import REGISTRY, WRITE_TOOLS

_MEANINGS = {
    'revision_read_back': 'A later change was followed by a matching current read. This cannot prove the edit was correct.',
    'revision_missing': 'The revision argument was omitted even if the skill was read.',
    'revision_mismatch': 'The supplied revision differed from the stored one.',
    'invalid_edit_fields': 'The set of edit fields was wrong. A patch uses old_text and new_text. A full edit uses content.',
}


def meanings(groups: list[dict]) -> dict:
    labels = {group['recovery'] for group in groups}
    labels.update(reason for group in groups for reason in group['reasons'])
    return {key: value for key, value in _MEANINGS.items() if key in labels}


def outcome_facts(result: dict) -> dict:
    facts = {}
    reason = result.get('reason')
    if result.get('outcome') == 'Failed' and isinstance(reason, str) and reason in SAFE_REASONS:
        facts['reason'] = reason
    if (isinstance(result.get('name'), str) and result['name'] in WRITE_TOOLS
            and result.get('outcome') in ('Success', 'Unchanged') and type(result.get('changed')) is bool):
        facts['changed'] = result['changed']
    return facts


@dataclass(frozen=True)
class Attempt:
    number: int
    action: str | None
    outcome: str
    facts: dict
    ref: dict

    @property
    def event(self):
        return self.ref['event_id']


def summarize(calls: list, evidence: list) -> list[dict]:
    """Group by skill across edit methods. Never join two unidentified skill targets."""
    groups = defaultdict(list)
    current_reads = defaultdict(list)
    readbacks = {}
    seen = set()
    for ordinal, result, ref in calls:
        name = result.get('name')
        if not isinstance(name, str) or name not in REGISTRY or not ordinal:
            continue
        number = int(ordinal)
        if number in seen:
            raise ValueError('Repeated tool result is ambiguous.')
        seen.add(number)
        spec = REGISTRY[name]
        action = result.get('action')
        if spec.action is None or action not in spec.action[1]:
            action = None
        outcome = result.get('outcome')
        target = None
        if name in ('manage_skill', 'read_skill'):
            target = result.get('skill_number')
            if type(target) is not int or target <= 0:
                target = -number  # Legacy summaries have no link to other calls.
            elif name == 'read_skill' and outcome == 'Success' and result.get('current_read') is True:
                current_reads[target].append(ref)
                verified = result.get('read_back_tool')
                if type(verified) is int and 0 < verified < number:
                    readbacks.setdefault((target, verified), ref)
        elif name == 'update_scratchpad':
            scope = result.get('pad_scope')
            target = scope if scope in ('personal', 'contact') else -number
        key = (name, None if name == 'manage_skill' else action, target)
        groups[key].append(Attempt(number, action, outcome, outcome_facts(result), ref))

    reports = []
    linked = {ref['event_id']: ref for ref in evidence}
    for (name, _, target), attempts in groups.items():
        failed = [call for call in attempts if call.outcome == 'Failed']
        if not failed:
            continue
        linked.update((call.event, call.ref) for call in attempts)
        changes = [call for call in attempts if call.facts.get('changed') is True]
        later = [call for call in attempts if call.event > failed[-1].event and call.outcome == 'Success']
        report = dict(tool=name, action=failed[0].action, first_failure_event_id=failed[0].event,
                      attempts=len(attempts), failed_attempts=len(failed),
                      reasons=dict(Counter(call.facts.get('reason', 'unknown') for call in failed)),
                      confirmed_changes=len(changes), later_success=bool(later), recovery='unconfirmed')
        if name == 'manage_skill':
            actions = Counter(call.action or 'unknown' for call in attempts)
            if len(actions) > 1:
                report['attempts_by_action'] = dict(actions)
            before = [ref for ref in current_reads[target] if ref['event_id'] < failed[0].event]
            if before:
                event = before[-1]['event_id']
                linked[event] = before[-1]
                report['prior_read_event_id'] = event
            if changes and changes[-1].event > failed[-1].event:
                change = changes[-1]
                report['last_change_event_id'] = change.event
                read = readbacks.get((target, change.number))
                if read and read['event_id'] > change.event:
                    linked[read['event_id']] = read
                    report.update(recovery='revision_read_back', read_back_event_id=read['event_id'])
        reports.append(report)
    evidence[:] = [linked[key] for key in sorted(linked)]
    return reports
