"""Execute a Qwen-Agent tool loop using only explicitly supplied local objects."""
from collections import deque
from collections.abc import Iterator, Sequence
from functools import partial
import json
from threading import Event

from qwen_agent import Agent
from qwen_agent.llm.schema import Message
from qwen_agent.tools import BaseTool

from marionette.logs import diagnostics
from marionette.model.tool_results import ToolEvidence, as_object, result_json, tool_action, write_feedback
from marionette.model.turn_progress import TurnProgress
from marionette.tools.registry import WRITE_TOOLS

RESULT_LIMIT = 1024


class Coordinator(Agent):
    """Run one turn, retaining complete tool batches in a private working history."""

    def __init__(self, model, tools: Sequence[BaseTool], closing: Event, *,
                 cancelled: Event | None = None, objective: str = ''):
        self.closing = closing
        self.cancelled = cancelled
        self.progress = TurnProgress(objective)
        self.request_number = 0
        self.tool_number = 0
        self.tool_evidence = ToolEvidence()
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

    def check_running(self) -> None:
        if self.cancelled is not None and self.cancelled.is_set():
            raise diagnostics.OperationCancelled('Generation cancelled.')
        if self.closing.is_set():
            raise RuntimeError('Session is closing.')

    def _run(self, messages: list[Message], lang='en', **kwargs) -> Iterator[list[Message]]:
        """Keep Qwen streaming and dispatch. Only the active model response is yielded."""
        self.working = messages  # Agent.run already copied the input.
        self.history_pairs = max(0, (len(messages) - 2) // 2)
        self.rounds = deque()
        functions = [tool.function for tool in self.function_map.values()]
        while True:
            self.check_running()
            current = []
            for current in self._call_llm(messages, functions, extra_generate_cfg={'lang': lang}):
                if current:
                    yield current
            if not current:
                raise RuntimeError('Empty model response.')
            batch = self._execute_batch(current)
            if not batch:
                return
            self._append_round(current, batch)

    def _execute_batch(self, current: list[Message]) -> list[Message]:
        batch = []
        for output in current:
            call, name, args, _ = self._detect_tool(output)
            if call:
                self.protocol_tool_id = output.extra.get('function_id', '1')
                result = self._call_tool(name, args)
                batch.append(Message(role='function', name=name, content=result,
                                     extra={'function_id': self.protocol_tool_id}))
        return batch

    def _append_round(self, current: list[Message], batch: list[Message]) -> None:
        # A snapshot covers all sections of one scope. Keep mixed batches intact.
        if self.rounds and (scope := self.pad_snapshot_scope(batch)):
            previous = self.working[-self.rounds[-1]:]
            if self.pad_snapshot_scope([msg for msg in previous if msg.role == 'function']) == scope:
                size = self.rounds.pop()
                del self.working[-size:]
        self.working.extend(current)
        self.working.extend(batch)
        self.rounds.append(len(current) + len(batch))

    @staticmethod
    def pad_snapshot_scope(batch: list[Message]) -> str | None:
        if not batch or any(m.name != 'update_scratchpad' for m in batch):
            return None
        results = [as_object(m.content) for m in batch]
        scope = results[-1].get('scope')
        if scope not in ('contact', 'personal') or not results[-1].get('pads'):
            return None
        if all(r.get('success') is True and r.get('scope') == scope for r in results):
            return scope
        return None

    def compact(self) -> None:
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
            self._shorten_result()
        diagnostics.log('Tool context compacted: condensed_results=' + str(self.progress.omitted))

    def _shorten_result(self) -> None:
        # A single large result may exceed the remaining allowance. Preserve its ID.
        for message in self.working[2:]:
            if message.role != 'function' or len(message.content) <= RESULT_LIMIT:
                continue
            self.progress.remember(message)
            excerpt = self.progress.excerpts.pop()
            content = result_json({'truncated': True, **excerpt})
            if len(content) > RESULT_LIMIT:
                brief = {'truncated': True, 'outcome': excerpt['outcome'], 'excerpt': excerpt['excerpt'][:120]}
                if excerpt.get('scope') in ('personal', 'contact'):
                    brief['scope'] = excerpt['scope']
                content = result_json(brief)
            message.content = content
            return
        raise ValueError('Objective and latest tool exchange exceed context budget; history is unchanged.')

    def _dispatch(self, name: str, arguments: str, **kwargs) -> str:
        self.check_running()
        if name not in self.function_map:
            raise RuntimeError(f'Tool is not enabled: {name}')
        diagnostics.log(f'Tool started: {name}.')
        invoke = partial(super()._call_tool, name, arguments, **kwargs)
        if name == 'browser':
            self.browser_used = True
            return invoke()
        result = self.progress.local_call(name, arguments, invoke)
        # A browser call later in this batch must already know about local data.
        browser = self.function_map.get('browser')
        if browser is not None:
            browser.privacy.observe_local(name, as_object(arguments), as_object(result))
        return result

    def _call_tool(self, tool_name: str, tool_args: str = '{}', **kwargs) -> str:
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
                result = self._dispatch(tool_name, tool_args, **kwargs)
            except diagnostics.OperationCancelled:
                raise
            except Exception:
                diagnostics.log('Tool result summary: ' + json.dumps({**summary, 'outcome': 'Failed'}, ensure_ascii=True))
                raise
            facts = self.tool_evidence.facts(tool_name, tool_args, result, self.tool_number)
            diagnostics.log('Tool result summary: ' + json.dumps({**summary, **facts}, ensure_ascii=True))
            self.progress.observe(tool_name, result, tool_args)
            # The framework can return an error as text. "Returned" describes
            # execution flow, not whether a tool's domain operation succeeded.
            if tool_name == 'query_logs':
                self.log_result_received = True
            diagnostics.log(f'Tool returned: {tool_name}.')
            if tool_name in WRITE_TOOLS:
                return write_feedback(tool_name, result, pad_updates=self.progress.pad_updates)
            return result
