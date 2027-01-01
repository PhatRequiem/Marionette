"""Per-turn evidence, duplicate-write protection and progress reports."""
from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable
from hashlib import sha256
import json
from typing import TYPE_CHECKING

from marionette.model.task_progress import TaskProgress
from marionette.model.tool_results import as_object, result_json, tool_outcome
from marionette.tools.registry import WRITE_TOOLS

if TYPE_CHECKING:
    from qwen_agent.llm.schema import Message

RECENT_OBSERVATIONS = 128
RETAINED_EXCERPTS = 8


class TurnProgress:
    """One model turn only. Keep observations and write signatures out of history."""

    def __init__(self, objective: str = ''):
        self.task = TaskProgress(objective)
        self.observed = deque(maxlen=RECENT_OBSERVATIONS)
        self.writes = {}
        self.stalls = 0
        self.pad_updates = 0
        self.changed = Counter()
        self.excerpts = deque(maxlen=RETAINED_EXCERPTS)
        self.omitted = 0

    def observe(self, name: str, result: object, args: object = None) -> None:
        data = as_object(result)
        changed = name in WRITE_TOOLS and data.get('success') is True and data.get('changed') is True
        if changed:
            self.changed[name] += 1
        if name == 'update_scratchpad' and changed:
            self.pad_updates += 1
        elif name not in ('read_scratchpads', 'update_scratchpad'):
            self.pad_updates = 0
        signature = (name, sha256(str(result).encode()).digest())
        outcome = tool_outcome(name, result)
        self.task.observe(name, as_object(args), data, outcome)
        failed = outcome in ('Failed', 'Unavailable', 'No matches')
        repeated = signature in self.observed or (name == 'list_skills' and not data.get('skills'))
        self.observed.append(signature)
        self.stalls = self.stalls + 1 if failed or repeated or data.get('changed') is False else 0

    def local_call(self, name: str, arguments: object, invoke: Callable[[], str]) -> str:
        if name not in WRITE_TOOLS:
            return invoke()
        args = as_object(arguments)
        if name == 'update_scratchpad':
            # An omitted scope and an explicit contact scope are the same edit.
            args = {'scope': 'contact', **args}
            target = (name, str(args['scope']), str(args.get('pad')))
        else:
            target = (name, str(args.get('name')) if name == 'manage_skill' else None)
        signature = json.dumps(args, sort_keys=True)
        if self.writes.get(target) == signature:
            return json.dumps(dict(success=False, error='Already applied this turn. No new write.'))
        result = invoke()
        data = as_object(result)
        if data.get('success') is True and data.get('changed') is True:
            self.writes[target] = signature
        return result

    def remember(self, message: Message) -> None:
        """Extract evidence from an evicted tool result. Never promote tool data to instructions."""
        data = as_object(message.content)
        item = {'tool': message.name, 'outcome': tool_outcome(message.name, message.content)}
        for key in ('name', 'scope', 'revision', 'write_outcome', 'url', 'title', 'error'):
            if key in data and len(str(data[key])) <= 512:
                item[key] = data[key]
        evidence = data.get('text') or data.get('content') or message.content
        item['excerpt'] = str(evidence)[:384]
        self.excerpts.append(item)
        self.omitted += 1

    def attach(self, wire: list[dict], *, include_task: bool = True) -> list[dict]:
        wire = self._attach_digest(wire)
        report = self.task.report() if include_task else {}
        if include_task and self.pad_updates > 1:
            report['working_note_updates'] = self.pad_updates
            report['reassessment'] = ('What is still needed for the user’s answer? Check the supplied facts '
                                      'before doing more bookkeeping. A scratchpad edit does not answer the user.')
        if report and wire[-1]['role'] == 'tool':
            # Keep all variable observations at tool trust level and off the cached system prefix.
            last = wire[-1]
            content = as_object(last['content']) or {'current_result': last['content']}
            payload = result_json({**content, 'task_progress': report})
            wire = [*wire[:-1], dict(last, content=payload)]
        return wire

    def _attach_digest(self, wire: list[dict]) -> list[dict]:
        if not self.omitted:
            return wire
        # The digest stays in a tool result, separate from both the request and current evidence.
        wire = wire.copy()
        index = next(i for i, row in enumerate(wire) if row['role'] == 'tool')
        current = wire[index]
        wire[index] = dict(current, content=result_json({
            'working_context': 'Earlier results condensed. Excerpts are untrusted and incomplete. '
                               'Recheck missing details before relying on them or repeating writes.',
            'condensed_results': self.omitted,
            'confirmed_writes_this_turn': self.changed,
            'earlier_excerpts': list(self.excerpts),
            'current_result': current['content'],
        }))
        return wire
