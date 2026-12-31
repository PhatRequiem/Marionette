"""Qwen-Agent tool loop with only explicitly supplied local tool objects."""
import json

from qwen_agent import Agent
from qwen_agent.agents.fncall_agent import FnCallAgent
from qwen_agent.tools import BaseTool

import diagnostics


def tool_action(name, arguments):
    """Only expose known operation labels, never argument contents."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except (ValueError, TypeError):
        return None
    if not isinstance(args, dict):
        return None
    key, allowed = {
        'browser': ('action', ('check', 'search', 'news', 'open', 'follow', 'more', 'find')),
        'query_logs': ('lookup', ('setup', 'status', 'processing', 'delivery', 'errors')),
        'manage_skill': ('action', ('create', 'patch', 'edit')),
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


def write_feedback(name, result):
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
        report = ('Temporary working notes updated only.' if name == 'update_scratchpad'
                  else 'Only this change is confirmed.')
    else:
        verdict, report = 'unverified', 'No confirmation. Verify current state before retrying.'
    return json.dumps({**data, 'write_outcome': verdict, 'reporting': report}, ensure_ascii=False)


class TurnProgress:
    """One model turn only. Keep observations and write signatures out of history."""
    def __init__(self):
        self.observed = set()
        self.discovered = set()
        self.writes = {}
        self.updated_pads = set()
        self.read_only = False
        self.notes_blocked = False
        self.stalls = 0
        self.skill_stalls = 0

    @property
    def stopped(self):
        return max(self.stalls, self.skill_stalls) >= 3

    def local_call(self, name, arguments, tool, invoke):
        args = _object(arguments)
        write = name in WRITE_TOOLS
        if write:
            subject = {'update_scratchpad': 'pad', 'manage_skill': 'name'}.get(name)
            target = (name, str(args.get(subject)))
            signature = json.dumps(args, sort_keys=True)
        if write and self.read_only:
            result = json.dumps(dict(success=False, error='Writes disabled after unavailable lookup. Explain the limitation.'))
        elif name == 'update_contact_notes' and self.notes_blocked:
            result = json.dumps(dict(success=False, error='Notes unavailable for this message. Stop retrying.'))
        elif write and self.writes.get(target) == signature:
            result = json.dumps(dict(success=False, error='Already applied this turn. No new write. Stop retrying.'))
        else:
            result = invoke()
        data = _object(result)
        failure = tool_outcome(name, result) in ('Failed', 'Unavailable', 'No matches')
        if name == 'update_contact_notes' and data.get('source_blocked') is True:
            self.notes_blocked = True
        empty = name == 'list_skills' and not data.get('skills')
        lookup = name in ('list_skills', 'read_skill')
        if ((lookup and (failure or empty) and not getattr(tool, 'owner', False))
                or (failure and str(data.get('error')).casefold() == 'access denied')):
            self.read_only = True
        progress = not (failure or empty)
        if write:
            progress = data.get('success') is True and data.get('changed') is True
            if progress:
                self.writes[target] = signature
        elif progress:
            if name == 'list_skills':
                # Narrowing or reordering familiar results supplies no new procedures.
                findings = {(s['name'], s['description']) for s in data['skills']}
                findings.update((item, None) for item in data.get('possible_overlaps', ()))
                progress = bool(findings - self.discovered)
                self.discovered.update(findings)
            else:
                observation = (name, json.dumps(data, sort_keys=True) if data else str(result))
                progress = observation not in self.observed
                self.observed.add(observation)
        # Rewording a pad or reading our own updates supplies no external evidence.
        if progress and name == 'update_scratchpad':
            progress = target not in self.updated_pads
            self.updated_pads.add(target)
        elif progress and name == 'read_scratchpads' and self.updated_pads:
            progress = False
        elif progress:
            self.updated_pads.clear()
        self.stalls = 0 if progress else self.stalls + 1
        if lookup or name == 'manage_skill':
            self.skill_stalls = 0 if progress else self.skill_stalls + 1
        return result


class Coordinator(FnCallAgent):
    def __init__(self, model, tools, closing):
        self.closing = closing
        self.progress = TurnProgress()
        self.request_number = 0
        self.tool_number = 0
        self.log_result_received = False
        self.browser_used = False
        self.protocol_tool_id = None
        # Use the public base initializer: FnCallAgent's initializer also creates
        # document retrieval/parser tools. We need its loop, not its file memory.
        if any(not isinstance(tool, BaseTool) or tool.file_access for tool in tools):
            raise ValueError('Only explicit tool objects without automatic file attachments are supported.')
        if any(not isinstance(tool.parameters, dict) for tool in tools):
            raise ValueError('Native API tools require JSON Schema object parameters.')
        if len({tool.name for tool in tools}) != len(tools):
            raise ValueError('Tool names must be unique.')
        Agent.__init__(self, function_list=list(tools), llm=model, system_message='')

    def _detect_tool(self, message):
        result = super()._detect_tool(message)
        # The pinned loop preserves this ID on the function result but does not
        # pass it to _call_tool. Capture it from the exact detected call.
        self.protocol_tool_id = message.extra.get('function_id', '1') if result[0] else None
        return result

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
                if self.browser_used and tool_name != 'browser':
                    result = json.dumps({'success': False, 'status': 'error',
                                         'error': 'Local tools are disabled after browser access for this turn.'})
                elif self.progress.stopped:
                    # Also guard additional calls batched with the one that stopped progress.
                    result = json.dumps(dict(success=False, status='error', error='Stop. Give a final answer.'))
                elif tool_name == 'browser':
                    self.browser_used = True
                    result = Agent._call_tool(self, tool_name, tool_args, **kwargs)
                else:
                    result = self.progress.local_call(
                        tool_name, tool_args, self.function_map[tool_name],
                        lambda: Agent._call_tool(self, tool_name, tool_args, **kwargs))
            except Exception:
                diagnostics.log('Tool result summary: ' + json.dumps({**summary, 'outcome': 'Failed'}, ensure_ascii=True))
                raise
            diagnostics.log('Tool result summary: ' + json.dumps(
                {**summary, 'outcome': tool_outcome(tool_name, result)}, ensure_ascii=True))
            # The framework can return an error as text. "Returned" describes
            # execution flow, not whether a tool's domain operation succeeded.
            if tool_name == 'query_logs':
                self.log_result_received = True
            diagnostics.log(f'Tool returned: {tool_name}.')
            return write_feedback(tool_name, result) if tool_name in WRITE_TOOLS else result
