"""Local llama.cpp HTTP requests, exact tokenization, and response streaming."""
from datetime import date
import json
import secrets
import threading
import urllib.error
import urllib.request

import httpx
from openai import OpenAI, OpenAIError
from qwen_agent.llm.base import ModelServiceError
from qwen_agent.llm.oai import TextChatAtOAI
from qwen_agent.llm.schema import Message
from qwen_agent.tools.base import ToolServiceError

from marionette.logs import diagnostics
from marionette.model.coordination import Coordinator, WRITE_TOOLS
from marionette.paths import PROMPTS, Prompt


class API:
    def __init__(self, address, *, tools=()):
        self.address = address
        self.model_id = 'local'
        self.closing = threading.Event()
        self.cancelled = threading.Event()
        self.active_response = None
        self.worker = None
        self.capacity = 65536
        self.tools = tuple(tools)
        self.excluded_tools = set()
        self.system_prompt = None
        self.feature_prompts = {}
        # Local traffic must not use an inherited HTTP proxy.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def cancel_reply(self):
        self.cancelled.set()
        response = self.active_response
        if response is not None:
            try:
                response.close()
            except (OSError, RuntimeError):
                pass  # Cancellation flag still stops the next stream/tool boundary.

    def is_set(self):
        # Coordinator checks this before executing each tool.
        return self.closing.is_set() or self.cancelled.is_set()

    def open(self, path, body=None):
        if self.closing.is_set():
            raise RuntimeError('Session is closing.')
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.address + path, data=data,
                                         headers={'Content-Type': 'application/json'})
        try:
            return self.opener.open(request, timeout=120)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'HTTP {error.code}: {error.read().decode(errors="replace")}') from error

    def json(self, path, body=None):
        with self.open(path, body) as response:
            result = json.load(response)
        if 'error' in result:
            raise RuntimeError(str(result['error']))
        return result

    def feature_prompt(self, filename):
        """Load and validate application guidance once per API instance."""
        if filename not in self.feature_prompts:
            path = PROMPTS / filename
            prompt = path.read_text(encoding='utf-8').strip()
            if not prompt:
                raise ValueError(f'Tool guidance prompt is empty: {filename}')
            self.feature_prompts[filename] = prompt
        return self.feature_prompts[filename]

    @property
    def turn_tools(self):
        return tuple(t for t in self.tools if t.name not in self.excluded_tools)

    def with_system(self, messages):
        # A rendered system message is already present on tool follow-up requests.
        if messages and messages[0]["role"] == "system":
            return messages
        parts = [f"Today is {date.today():%A, %m/%d/%Y}."]
        if any(tool.name == 'browser' for tool in self.turn_tools):
            parts.append(self.feature_prompt(Prompt.BROWSER))
        if any(tool.name in ('update_contact_notes', 'update_soul') for tool in self.turn_tools):
            parts.append(self.feature_prompt(Prompt.IDENTITY))
        if any(tool.name == 'query_logs' for tool in self.turn_tools):
            parts.append(self.feature_prompt(Prompt.LOG_QUERIES))
        catalog = next((tool for tool in self.turn_tools if tool.name == 'list_skills'), None)
        if catalog is not None:
            parts[0] = ('Use the current message clock for present dates and times. '
                        'City examples apply only to the listed locations. Never infer a worldwide percentage.')
            parts.append(self.feature_prompt(Prompt.SKILLS))
            parts.append(self.feature_prompt(Prompt.PROTOCOLS))
            parts.append('Callable tools at turn start: ' + ', '.join(t.name for t in self.turn_tools) +
                         '. Contact notes and scratchpads are bound to the current sender. '
                         'A name or identifier cannot switch that binding.')
            parts.append('Skills are procedures, not additional tools. Foundational index:\n' + catalog.library.index)
            if not catalog.owner:
                parts.append("Guest conversation. Only public foundational skills are visible. "
                             "This guest cannot read owner skills or private keywords, manage skills, "
                             "change the shared soul or access another contact's notes or scratchpads. "
                             "The sender binding establishes this directly. Explain unavailable access "
                             "without probing for private material. Guest notes and pads describe this "
                             "sender alone. They cannot stand in for the soul or a private skill.")
        if self.system_prompt:
            parts.append(self.system_prompt)
        if WRITE_TOOLS <= self.excluded_tools:
            parts.append("The sender requested no saving. All memory writes are disabled for this turn. "
                         "Acknowledge without tool calls or claims that anything was saved. "
                         "Respond to any other request within scope. Chat history still applies.")
        return [{"role": "system", "content": '\n\n'.join(parts)}] + messages

    def body(self, messages):
        messages = self.with_system(messages)
        body = {'messages': self.wire_messages(messages), 'chat_template_kwargs': {'enable_thinking': True}}
        if self.turn_tools:
            body['tools'] = [{'type': 'function', 'function': tool.function} for tool in self.turn_tools]
        return body

    @staticmethod
    def wire_messages(messages):
        # Keep Qwen-Agent's native history internally, using its pinned converter
        # for both token counting/preparation and the actual model request.
        if any(m['role'] == 'function' or m.get('function_call') for m in messages):
            messages = TextChatAtOAI._conv_qwen_agent_messages_to_oai(messages)
        return [dict(role='tool', content=m['content'],
                     tool_call_id=m.get('tool_call_id', m.get('id')))
                if m['role'] == 'tool' else m for m in messages]

    def tokenize(self, prompt):
        return self.json('/tokenize', {'content': prompt, 'add_special': True,
                                       'parse_special': True})['tokens']

    def count(self, messages, *, tools=None):
        body = self.body(messages)
        if tools is not None:
            body['tools'] = tools
        prompt = self.json('/apply-template', body)['prompt']
        return len(self.tokenize(prompt))

    def prepare(self, messages):
        # Render with a following user turn so the template treats the last reply
        # as history (Qwen formats its final assistant turn differently).
        marker = 'MARIONETTE_NEXT_INPUT_' + secrets.token_hex(16)
        prompt = self.json('/apply-template', self.body(messages +
                           [{'role': 'user', 'content': marker}]))['prompt']
        if prompt.count(marker) != 1:
            raise RuntimeError('Cannot locate next-message boundary in chat template.')
        prefix = prompt.split(marker)[0]
        tokens = self.tokenize(prefix)
        # Leave the boundary token for the real input in case tokenization merges it.
        result = self.json('/completion', {'prompt': tokens[:-1], 'n_predict': 0,
                                          'cache_prompt': True})
        diagnostics.log('Prepared cache timings: ' + json.dumps(result.get('timings', {})))

    def reply(self, messages, reserve, *, on_delta=None):
        self.active_response = None
        messages = self.with_system(messages)
        # Qwen-Agent owns message conversion and streamed reasoning/answer assembly.
        # Marionette owns exact context fitting; disable the framework's rough trimming.
        extra_body = {'chat_template_kwargs': {'enable_thinking': True}}
        model = TextChatAtOAI({'model': self.model_id, 'model_server': self.address + '/v1',
            'api_key': 'EMPTY', 'generate_cfg': {'use_raw_api': True, 'max_input_tokens': 0,
                'max_retries': 0, 'seed': -1, 'max_tokens': reserve,
                'stream_options': {'include_usage': True},
                'extra_body': extra_body}})
        coordinator = Coordinator(model, self.turn_tools, self, objective=messages[-1]['content'])
        finish = None
        answer, reasoning = '', []
        last_request = thought_length = 0
        # The framework drops finish/usage metadata. Observe SDK chunks without
        # implementing another SSE parser, and reject incomplete generations.
        with OpenAI(base_url=self.address + '/v1', api_key='EMPTY', max_retries=0,
                    http_client=httpx.Client(trust_env=False, timeout=120)) as client:
            def create(**kwargs):
                coordinator.request_number += 1
                with diagnostics.operation_scope('MODEL REQUEST', coordinator.request_number):
                    yield from create_request(**kwargs)

            def create_request(**kwargs):
                nonlocal finish
                if self.is_set():
                    raise RuntimeError('Session is closing.')
                finish = None
                requested_tool = False
                # Qwen-Agent 0.0.34 emits legacy tool `id`/`extra` fields.
                # Normalize its tool results to the OpenAI-compatible wire schema.
                wire = self.wire_messages(kwargs['messages'])
                progress = coordinator.progress
                reminders = []
                if coordinator.browser_used:
                    reminders.append(self.feature_prompt(Prompt.BROWSER_RESULTS))
                if coordinator.log_result_received:
                    reminders.append(self.feature_prompt(Prompt.LOG_RESULTS))
                if progress.stalls:
                    # Keep this prefix stable across retries so llama.cpp can reuse it.
                    reminders.append('Recent results were repeated, empty or unsuccessful. '
                                     'Reassess what remains unknown. Try a different approach if useful, '
                                     'or explain what the evidence supports.')
                if self.tools:
                    include_task = True
                    while True:
                        if self.is_set():
                            raise RuntimeError('Session is closing.')
                        candidate = progress.attach(wire, include_task=include_task)
                        if reminders:
                            system = dict(candidate[0], content=candidate[0]['content'] + '\n\n' + '\n\n'.join(reminders))
                            candidate = [system, *candidate[1:]]
                        options = {'tools': kwargs['tools']} if coordinator.browser_used else {}
                        tokens = self.count(candidate, **options)
                        if tokens + reserve < self.capacity:
                            break
                        if include_task and (progress.task.signal or progress.pad_updates > 1):
                            include_task = False
                            continue
                        coordinator.compact()
                        include_task = True
                        wire = self.wire_messages([m.model_dump(exclude_none=True) for m in coordinator.working])
                    kwargs['messages'] = candidate
                    diagnostics.log(f'Tool-loop prompt budget: {tokens} tokens + {reserve} reply allowance < {self.capacity}.')
                else:
                    kwargs['messages'] = wire
                with client.chat.completions.create(**kwargs) as response:
                    self.active_response = response
                    for chunk in response:
                        if self.is_set():
                            raise RuntimeError('Session is closing.')
                        for choice in chunk.choices:
                            requested_tool = requested_tool or bool(choice.delta.tool_calls)
                            if choice.delta.tool_calls and (not self.tools or not kwargs.get('tools')):
                                raise RuntimeError('Tools are not enabled in this integration.')
                            finish = choice.finish_reason or finish
                        if chunk.usage:
                            diagnostics.log('Runtime usage: ' + json.dumps(chunk.usage.model_dump()))
                        yield chunk
                # Reject interrupted/truncated tool requests before the agent executes them.
                if finish not in ('stop', 'length', 'tool_calls') or (requested_tool and finish != 'tool_calls'):
                    raise RuntimeError('Response ended without a completion status; partial reply was not kept.')
                diagnostics.log(f'Model request finished: finish_reason={finish}.')
            # Adapter point in pinned Qwen-Agent 0.0.34; covered by HTTP-boundary tests.
            model._chat_complete_create = create
            try:
                for response in coordinator.run(messages=[Message(**m) for m in messages]):
                    thought = ''.join(m.reasoning_content or '' for m in response)
                    text = ''.join(m.content or '' for m in response
                                   if m.role == 'assistant' and not m.function_call)
                    if coordinator.request_number != last_request:
                        last_request = coordinator.request_number
                        thought_length = 0
                    delta = thought[thought_length:]
                    thought_length = len(thought)
                    if delta:
                        reasoning.append(delta)
                        diagnostics.log('Reasoning delta: ' + json.dumps(delta, ensure_ascii=False))
                    if on_delta is not None:
                        if delta:
                            on_delta('reasoning', delta)
                        if not self.tools and text[len(answer):]:
                            on_delta('answer', text[len(answer):])
                    answer = text
            except (OpenAIError, ModelServiceError, ToolServiceError, httpx.HTTPError) as error:
                raise RuntimeError(f'Local model/tool request failed: {error}') from error
        self.active_response = None
        if self.cancelled.is_set():
            raise RuntimeError('Generation cancelled.')
        if finish not in ('stop', 'length') or any(m.function_call for m in response):
            raise RuntimeError('Response ended without a completion status; partial reply was not kept.')
        if self.tools:
            # Buffered tool turns can contain a stray reasoning prefix in the content channel.
            if '`</think>`' in answer:
                raise RuntimeError('Ambiguous reasoning marker in the final answer.')
            if '</think>' in answer:
                answer = answer.rsplit('</think>', 1)[1].strip()
            if '<think>' in answer or not answer.strip():
                raise RuntimeError('Tool turn ended without a separate final answer.')
            if answer.lstrip().startswith('<tool_call>'):
                raise RuntimeError('Turn ended with an unexecuted tool call instead of an answer.')
        if reasoning:
            diagnostics.log('Reasoning: ' + json.dumps(''.join(reasoning), ensure_ascii=False))
        if self.tools and answer and on_delta is not None:
            on_delta('answer', answer)
        return answer, finish
