"""Adapt one Qwen-Agent turn, including follow-up requests, to the local SDK stream."""
from __future__ import annotations

from collections.abc import Callable, Iterator
import json
from typing import TYPE_CHECKING

import httpx
from openai import APIConnectionError, OpenAI, OpenAIError
from openai.types.chat import ChatCompletionChunk
from qwen_agent.llm.base import ModelServiceError
from qwen_agent.llm.schema import Message
from qwen_agent.tools.base import ToolServiceError

from marionette.logs import diagnostics
from marionette.model.coordination import Coordinator

if TYPE_CHECKING:
    from marionette.model.inference import API

DeltaHandler = Callable[[str, str], None]
INCOMPLETE = 'Response ended without a completion status; partial reply was not kept.'


def final_tool_answer(answer: str) -> str:
    """Tool turns stay buffered until the final answer is distinct from reasoning."""
    if '`</think>`' in answer:
        raise RuntimeError('Ambiguous reasoning marker in the final answer.')
    if '</think>' in answer:
        answer = answer.rsplit('</think>', 1)[1].strip()
    if '<think>' in answer or not answer.strip():
        raise RuntimeError('Tool turn ended without a separate final answer.')
    if answer.lstrip().startswith('<tool_call>'):
        raise RuntimeError('Turn ended with an unexecuted tool call instead of an answer.')
    return answer


class ReplyStream:
    """Keep request metadata and the selected tools scoped to one reply."""

    def __init__(self, api: API, client: OpenAI, coordinator: Coordinator, reserve: int):
        self.api = api
        self.client = client
        self.coordinator = coordinator
        self.reserve = reserve
        self.selection = api.selection
        self.finish: str | None = None

    def _fit_request(self, wire: list[dict]) -> list[dict]:
        coordinator = self.coordinator
        progress = coordinator.progress
        reminders = self.api.prompts.reminders(
            browser_used=coordinator.browser_used, log_result_received=coordinator.log_result_received,
            stalls=progress.stalls)
        include_task = True
        while True:
            coordinator.check_running()
            candidate = progress.attach(wire, include_task=include_task)
            if reminders:
                system = dict(candidate[0], content=candidate[0]['content'] + '\n\n' + reminders)
                candidate = [system, *candidate[1:]]
            tokens = self.api.count(candidate)
            if tokens + self.reserve < self.api.capacity:
                diagnostics.log(f'Tool-loop prompt budget: {tokens} tokens + {self.reserve} '
                                f'reply allowance < {self.api.capacity}.')
                return candidate
            # Drop the optional progress report before evicting any history.
            if include_task and (progress.task.signal or progress.pad_updates > 1):
                include_task = False
                continue
            coordinator.compact()
            include_task = True
            history = [m.model_dump(exclude_none=True) for m in coordinator.working]
            wire = self.api.wire_messages(history)

    def create(self, **kwargs) -> Iterator[ChatCompletionChunk]:
        """Qwen-Agent 0.0.34 hook. Observe finish and usage fields before conversion."""
        self.coordinator.request_number += 1
        with diagnostics.operation_scope('MODEL REQUEST', self.coordinator.request_number):
            self.coordinator.check_running()
            self.finish = None
            wire = self.api.wire_messages(kwargs['messages'])
            if self.selection.effective:
                if kwargs.get('tools') != self.selection.schemas():
                    raise RuntimeError('Model tool schemas differ from the current selection.')
                wire = self._fit_request(wire)
            kwargs['messages'] = wire
            yield from self._chunks(**kwargs)

    def _read_chunks(self, response) -> Iterator[ChatCompletionChunk]:
        # Closing an active response on /cancel can interrupt a blocking read.
        try:
            yield from response
        except (APIConnectionError, httpx.TransportError, httpx.StreamClosed, OSError) as error:
            if self.api.cancelled.is_set():
                raise diagnostics.OperationCancelled('Generation cancelled.') from error
            raise

    def _chunks(self, **kwargs) -> Iterator[ChatCompletionChunk]:
        requested_tool = False
        try:
            with self.client.chat.completions.create(**kwargs) as response:
                self.api.active_response = response
                for chunk in self._read_chunks(response):
                    self.coordinator.check_running()
                    for choice in chunk.choices:
                        if choice.delta.tool_calls:
                            requested_tool = True
                            if not self.selection.effective or not kwargs.get('tools'):
                                raise RuntimeError('Tools are not enabled in this integration.')
                        self.finish = choice.finish_reason or self.finish
                    if chunk.usage:
                        diagnostics.log('Runtime usage: ' + json.dumps(chunk.usage.model_dump()))
                    yield chunk
        finally:
            self.api.active_response = None
        # A closed stream can also end cleanly, without a final chunk.
        self.coordinator.check_running()
        # A truncated tool call must fail before control returns to dispatch.
        if self.finish not in ('stop', 'length', 'tool_calls') or (requested_tool and self.finish != 'tool_calls'):
            raise RuntimeError(INCOMPLETE)
        diagnostics.log(f'Model request finished: finish_reason={self.finish}.')

    def run(self, messages: list[dict], on_delta: DeltaHandler | None) -> tuple[str, str]:
        answer = ''
        reasoning = []
        response = []
        last_request = thought_length = 0
        try:
            for response in self.coordinator.run(messages=[Message(**m) for m in messages]):
                # Qwen-Agent emits cumulative text, starting over for every request.
                if self.coordinator.request_number != last_request:
                    last_request = self.coordinator.request_number
                    thought_length = 0
                thought = ''.join(m.reasoning_content or '' for m in response)
                delta = thought[thought_length:]
                thought_length = len(thought)
                if delta:
                    reasoning.append(delta)
                    diagnostics.log('Reasoning delta: ' + json.dumps(delta, ensure_ascii=False))
                    if on_delta is not None:
                        on_delta('reasoning', delta)
                text = ''.join(m.content or '' for m in response if m.role == 'assistant' and not m.function_call)
                if on_delta is not None and not self.selection.effective and text[len(answer):]:
                    on_delta('answer', text[len(answer):])
                answer = text
        except (OpenAIError, ModelServiceError, ToolServiceError, httpx.HTTPError) as error:
            raise RuntimeError(f'Local model/tool request failed: {error}') from error

        if self.api.cancelled.is_set():
            raise diagnostics.OperationCancelled('Generation cancelled.')
        if self.finish not in ('stop', 'length') or any(m.function_call for m in response):
            raise RuntimeError(INCOMPLETE)
        if self.selection.effective:
            answer = final_tool_answer(answer)
        if reasoning:
            diagnostics.log('Reasoning: ' + json.dumps(''.join(reasoning), ensure_ascii=False))
        if self.selection.effective and on_delta is not None:
            on_delta('answer', answer)
        return answer, self.finish
