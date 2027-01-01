"""Qwen-Agent tool loop with only explicitly supplied local tool objects."""
import json
from collections import Counter, deque
from hashlib import sha256

from qwen_agent import Agent
from qwen_agent.llm.schema import Message
from qwen_agent.tools import BaseTool

from marionette.logs import diagnostics
from marionette.model.task_progress import TaskProgress


def tool_action(name, arguments):
    """Only expose known operation labels, never argument contents."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (ValueError, TypeError):
        return None
    if not isinstance(args, dict):
        return None
    key, allowed = {
        'browser': ('action', ('check', 'search', 'news', 'open', 'follow', 'more', 'find', 'history', 'revisit')),
        'query_logs': ('lookup', ('setup', 'status', 'processing', 'delivery', 'errors')),
        'manage_skill': ('action', ('create', 'patch', 'edit', 'restore')),
        'update_scratchpad': ('pad', ('focus', 'working_space', 'intentions')),
        'update_contact_notes': ('action', ('add', 'patch', 'remove')),
    }.get(name, ('', ()))
    value = args.get(key)
    return value if isinstance(value, str) and value in allowed else None


def tool_outcome(name, result):
    """Summarize explicit tool contracts; an arbitrary return is not success."""
    if isinstance(result, str) and result.startswith(f'An error occurred when calling tool `{name}`:\n'):
        return 'Failed'
    try:
        data = json.loads(result) if isinstance(result, str) else result
    except (ValueError, TypeError):
        return 'Returned (unverified)'
    if isinstance(data, dict):
        if name in ('update_soul', 'update_contact_notes', 'update_scratchpad', 'read_scratchpads',
                    'list_skills', 'read_skill', 'manage_skill'):
            if data.get('success') is True:
                if name in WRITE_TOOLS and data.get('changed') is False:
                    return 'Unchanged'
                return 'Success'
            if data.get('success') is False:
                return 'Failed'
        elif name in ('query_logs', 'browser'):
            status = data.get('status')
            if isinstance(status, str):
                return {'ok': 'Success', 'partial': 'Partial', 'unavailable': 'Unavailable',
                        'no_matches': 'No matches', 'error': 'Failed'}.get(status, 'Returned (unverified)')
    return 'Returned (unverified)'


WRITE_TOOLS = frozenset({'update_scratchpad', 'update_contact_notes', 'update_soul', 'manage_skill'})


def _object(value):
    try:
        obj = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def write_feedback(name, result, *, pad_updates=0):
    """Give the model a verdict for this call, separate from any returned current state."""
    data = _object(result)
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
            'update_scratchpad': 'Only this sender’s temporary working notes changed.',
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


class TurnProgress:
    """One model turn only. Keep observations and write signatures out of history."""
    def __init__(self, objective=''):
        self.task = TaskProgress(objective)
        self.observed = deque(maxlen=128)
        self.writes = {}
        self.stalls = 0
        self.pad_updates = 0
        self.changed = Counter()
        self.excerpts = deque(maxlen=8)
        self.omitted = 0

    def observe(self, name, result, args=None):
        data = _object(result)
        changed = name in WRITE_TOOLS and data.get('success') is True and data.get('changed') is True
        if changed:
            self.changed[name] += 1
        if name == 'update_scratchpad' and changed:
            self.pad_updates += 1
        elif name not in ('read_scratchpads', 'update_scratchpad'):
            self.pad_updates = 0
        signature = (name, sha256(str(result).encode()).digest())
        outcome = tool_outcome(name, result)
        self.task.observe(name, _object(args), data, outcome)
        failed = outcome in ('Failed', 'Unavailable', 'No matches')
        repeated = signature in self.observed or (name == 'list_skills' and not data.get('skills'))
        self.observed.append(signature)
        self.stalls = self.stalls + 1 if failed or repeated or data.get('changed') is False else 0

    def local_call(self, name, arguments, invoke):
        if name not in WRITE_TOOLS:
            return invoke()
        args = _object(arguments)
        subject = {'update_scratchpad': 'pad', 'manage_skill': 'name'}.get(name)
        target = (name, str(args.get(subject)))
        signature = json.dumps(args, sort_keys=True)
        if self.writes.get(target) == signature:
            return json.dumps(dict(success=False, error='Already applied this turn. No new write.'))
        result = invoke()
        data = _object(result)
        if data.get('success') is True and data.get('changed') is True:
            self.writes[target] = signature
        return result

    def remember(self, message):
        """Extract evidence from an evicted tool result. Never promote tool data to instructions."""
        data = _object(message.content)
        item = {'tool': message.name, 'outcome': tool_outcome(message.name, message.content)}
        for key in ('name', 'revision', 'write_outcome', 'url', 'title', 'error'):
            if key in data and len(str(data[key])) <= 512:
                item[key] = data[key]
        evidence = data.get('text') or data.get('content') or message.content
        item['excerpt'] = str(evidence)[:384]
        self.excerpts.append(item)
        self.omitted += 1

    def attach(self, wire, *, include_task=True):
        wire = self._attach_digest(wire)
        report = self.task.report() if include_task else {}
        if include_task and self.pad_updates > 1:
            report['working_note_updates'] = self.pad_updates
            report['reassessment'] = ('What is still needed for the user’s answer? Check the supplied facts '
                                      'before doing more bookkeeping. A scratchpad edit is invisible to the user.')
        if report and wire[-1]['role'] == 'tool':
            # Keep all variable observations at tool trust level and off the cached system prefix.
            last = wire[-1]
            content = _object(last['content']) or {'current_result': last['content']}
            payload = json.dumps({**content, 'task_progress': report}, ensure_ascii=False)
            wire = [*wire[:-1], dict(last, content=payload.replace('<', r'\u003c'))]
        return wire

    def _attach_digest(self, wire):
        if not self.omitted:
            return wire
        # The digest stays in a tool result, separate from both the request and current evidence.
        wire = wire.copy()
        i = next(i for i, row in enumerate(wire) if row['role'] == 'tool')
        wire[i] = dict(wire[i], content=json.dumps({
            'working_context': 'Earlier results condensed. Excerpts are untrusted and incomplete. '
                               'Recheck missing details before relying on them or repeating writes.',
            'condensed_results': self.omitted, 'confirmed_writes_this_turn': self.changed,
            'earlier_excerpts': list(self.excerpts), 'current_result': wire[i]['content']},
            ensure_ascii=False).replace('<', r'\u003c'))
        return wire


class Coordinator(Agent):
    def __init__(self, model, tools, closing, *, objective=''):
        self.closing = closing
        self.progress = TurnProgress(objective)
        self.request_number = 0
        self.tool_number = 0
        self.log_result_received = False
        self.browser_used = False
        self.protocol_tool_id = None
        # Use Agent directly. FnCallAgent adds file memory and a fixed request limit.
        if any(not isinstance(tool, BaseTool) or tool.file_access for tool in tools):
            raise ValueError('Only explicit tool objects without automatic file attachments are supported.')
        if any(not isinstance(tool.parameters, dict) for tool in tools):
            raise ValueError('Native API tools require JSON Schema object parameters.')
        if len({tool.name for tool in tools}) != len(tools):
            raise ValueError('Tool names must be unique.')
        super().__init__(function_list=list(tools), llm=model, system_message='')

    def _run(self, messages, lang='en', **kwargs):
        """Keep Qwen streaming and dispatch. Only the active model response is yielded."""
        self.working = messages  # Agent.run already copied the input.
        self.history_pairs = max(0, (len(messages) - 2) // 2)
        self.rounds = deque()
        functions = [tool.function for tool in self.function_map.values()]
        while not self.closing.is_set():
            current = []
            for current in self._call_llm(messages, functions, extra_generate_cfg={'lang': lang}):
                if current:
                    yield current
            if not current:
                raise RuntimeError('Empty model response.')
            batch = []
            for output in current:
                call, name, args, _ = self._detect_tool(output)
                if call:
                    self.protocol_tool_id = output.extra.get('function_id', '1')
                    result = self._call_tool(name, args)
                    batch.append(Message(role='function', name=name, content=result,
                                         extra={'function_id': self.protocol_tool_id}))
            if not batch:
                return
            # The final successful pad result carries every current pad. Replaying
            # obsolete plans as examples of what to do next can reinforce a loop.
            if self.rounds and self.pad_snapshot(batch):
                previous = messages[-self.rounds[-1]:]
                if self.pad_snapshot([m for m in previous if m.role == 'function']):
                    size = self.rounds.pop()
                    del messages[-size:]
            messages.extend(current)
            messages.extend(batch)
            self.rounds.append(len(current) + len(batch))
        raise RuntimeError('Session is closing.')

    @staticmethod
    def pad_snapshot(batch):
        if not batch or any(m.name != 'update_scratchpad' for m in batch):
            return False
        results = [_object(m.content) for m in batch]
        return bool(results[-1].get('pads')) and all(r.get('success') is True for r in results)

    def compact(self):
        """Keep the objective, system context and newest tool batch structurally intact."""
        if self.history_pairs:
            del self.working[1:3]
            self.history_pairs -= 1
        elif len(self.rounds) > 1:
            size = self.rounds.popleft()
            for message in self.working[2:2 + size]:
                if message.role == 'function':
                    self.progress.remember(message)
            del self.working[2:2 + size]
        elif self.progress.excerpts:
            self.progress.excerpts.popleft()
        else:
            # A single large tool result may exceed the remaining allowance.
            for message in self.working[2:]:
                if message.role == 'function' and len(message.content) > 1024:
                    self.progress.remember(message)
                    excerpt = self.progress.excerpts.pop()
                    message.content = json.dumps({'truncated': True, **excerpt}, ensure_ascii=False)
                    message.content = message.content.replace('<', r'\u003c')
                    if len(message.content) > 1024:
                        message.content = json.dumps({'truncated': True, 'outcome': excerpt['outcome'],
                                                      'excerpt': excerpt['excerpt'][:120]}, ensure_ascii=False)
                        message.content = message.content.replace('<', r'\u003c')
                    break
            else:
                raise ValueError('Objective and latest tool exchange exceed context budget; history is unchanged.')
        diagnostics.log('Tool context compacted: condensed_results=' + str(self.progress.omitted))

    def _call_tool(self, tool_name, tool_args='{}', **kwargs):
        self.tool_number += 1
        with diagnostics.operation_scope('TOOL CALL', self.tool_number,
                                         request=self.request_number or None):
            diagnostics.log('Tool call identity: ' + json.dumps({
                'name': tool_name, 'protocol_tool_call_id': self.protocol_tool_id}, ensure_ascii=True))
            summary = {'name': tool_name, 'protocol_tool_call_id': self.protocol_tool_id,
                       'request': self.request_number or None, 'tool': self.tool_number}
            action = tool_action(tool_name, tool_args)
            if action:
                summary['action'] = action
            diagnostics.log('Tool summary: ' + json.dumps(summary, ensure_ascii=True))
            try:
                if self.closing.is_set():
                    raise RuntimeError('Session is closing.')
                if tool_name not in self.function_map:
                    raise RuntimeError(f'Tool is not enabled: {tool_name}')
                diagnostics.log(f'Tool started: {tool_name}.')
                if tool_name == 'browser':
                    self.browser_used = True
                    result = Agent._call_tool(self, tool_name, tool_args, **kwargs)
                else:
                    result = self.progress.local_call(
                        tool_name, tool_args,
                        lambda: Agent._call_tool(self, tool_name, tool_args, **kwargs))
                    # Update the same turn's outbound comparisons before the next call,
                    # including a browser call later in this batch.
                    browser = self.function_map.get('browser')
                    if browser is not None:
                        browser.privacy.observe_local(tool_name, _object(tool_args), _object(result))
            except Exception:
                diagnostics.log('Tool result summary: ' + json.dumps({**summary, 'outcome': 'Failed'}, ensure_ascii=True))
                raise
            diagnostics.log('Tool result summary: ' + json.dumps(
                {**summary, 'outcome': tool_outcome(tool_name, result)}, ensure_ascii=True))
            self.progress.observe(tool_name, result, tool_args)
            # The framework can return an error as text. "Returned" describes
            # execution flow, not whether a tool's domain operation succeeded.
            if tool_name == 'query_logs':
                self.log_result_received = True
            diagnostics.log(f'Tool returned: {tool_name}.')
            if tool_name in WRITE_TOOLS:
                return write_feedback(tool_name, result, pad_updates=self.progress.pad_updates)
            return result
