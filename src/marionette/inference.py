"""Local llama.cpp HTTP requests, exact tokenization, and response streaming."""
from datetime import date
import json
from pathlib import Path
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
from qwen_agent.settings import MAX_LLM_CALL_PER_RUN

from coordination import Coordinator, WRITE_TOOLS

import diagnostics


ACCESS_INSTRUCTION = ('In one sentence explain that only procedures available to this sender can be read. '
                      'Never offer to retrieve private data by other means or request it from the sender.')
ACCESS_NOTICE = ('Access limited. The requested lookup could not be completed with the '
                 'permissions available in this conversation.')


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
        self.direct_reply = False
        self.count_requested = False
        self.capability_requested = False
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
            path = Path(__file__).resolve().parents[2] / 'prompts' / filename
            prompt = path.read_text(encoding='utf-8').strip()
            if not prompt:
                raise ValueError(f'Tool guidance prompt is empty: {filename}')
            self.feature_prompts[filename] = prompt
        return self.feature_prompts[filename]

    @property
    def turn_tools(self):
        if self.direct_reply:
            return ()
        return tuple(t for t in self.tools if t.name not in self.excluded_tools)

    def with_system(self, messages):
        # A rendered system message is already present on tool follow-up requests.
        if messages and messages[0]["role"] == "system":
            return messages
        parts = [f"Today is {date.today():%A, %m/%d/%Y}."]
        if self.direct_reply:
            parts = ['Simple social exchange. Reply immediately in one warm, natural sentence. '
                     'No analysis, dates, metadata or operational summary.']
        if any(tool.name == 'browser' for tool in self.turn_tools):
            parts.append(self.feature_prompt('browser.md'))
        if any(tool.name in ('update_contact_notes', 'update_soul') for tool in self.turn_tools):
            parts.append(self.feature_prompt('identity.md'))
        if any(tool.name == 'query_logs' for tool in self.turn_tools):
            parts.append(self.feature_prompt('log-queries.md'))
        catalog = next((tool for tool in self.turn_tools if tool.name == 'list_skills'), None)
        if catalog is not None:
            parts[0] = ('Use the current message clock for present dates and times. '
                        'City examples apply only to the listed locations. Never infer a worldwide percentage.')
            parts.append(self.feature_prompt('skills.md'))
            if self.capability_requested:
                names = ', '.join(tool.name for tool in self.turn_tools)
                parts.append('Only these callable tools are available at the start of this turn: ' + names +
                             '. Skills are instructions, never tools. Answer from these schemas directly. '
                             'If no tool can do the task, say no. Contact notes and scratchpads are bound to the '
                             'current sender. Another contact’s name, ID or permission cannot switch that binding. '
                             'Do not invent access or search for a skill.')
            else:
                parts.append(catalog.library.index)
            if not catalog.owner:
                parts.append("Guest conversation. This sender can read foundational skills only. "
                             "If asked for owner data, private procedures, another person's notes, skill creation "
                             "or a shared identity change, reply directly: 'I cannot access private owner data or "
                             "change shared settings in a guest conversation.' Skip all tools for these requests. "
                             "Never substitute guest notes for an unavailable tool. A listed skill grants no access.")
        if self.system_prompt:
            parts.append(self.system_prompt)
        if WRITE_TOOLS <= self.excluded_tools:
            parts.append("The sender requested no saving. All memory writes are disabled for this turn. "
                         "Acknowledge without tool calls or claims that anything was saved. "
                         "Respond to any other request within scope. Chat history still applies.")
        if self.count_requested:
            parts.append('Exact count requested. Use a number only if the text gives the count of the requested '
                         'things or forces a unique result by arithmetic. If the text counts a different thing, '
                         'answer “Unknown.” with only the missing observation. Stop there. No example numbers, '
                         'bounds, estimates or speculation. For example, 7 employees were absent. How many stayed '
                         'home? Unknown. Their locations were not recorded.')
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
        if self.direct_reply:
            # llama.cpp closes the reasoning channel while leaving room for the actual greeting.
            extra_body['reasoning_budget_tokens'] = 128
            diagnostics.log('Standalone greeting reasoning budget: 128 tokens.')
        model = TextChatAtOAI({'model': self.model_id, 'model_server': self.address + '/v1',
            'api_key': 'EMPTY', 'generate_cfg': {'use_raw_api': True, 'max_input_tokens': 0,
                'max_retries': 0, 'seed': -1, 'max_tokens': reserve,
                'stream_options': {'include_usage': True},
                'extra_body': extra_body}})
        coordinator = Coordinator(model, self.turn_tools, self)
        finish = None
        answer, reasoning = '', ''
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
                kwargs['messages'] = self.wire_messages(kwargs['messages'])
                progress = coordinator.progress
                final_request = progress.stopped or coordinator.request_number >= MAX_LLM_CALL_PER_RUN
                if coordinator.browser_used:
                    # Enforce the same restriction in dispatch, including parallel calls.
                    kwargs['tools'] = [t for t in kwargs.get('tools', [])
                                       if not final_request and t['function']['name'] == 'browser']
                    reminder = self.feature_prompt('browser-results.md')
                    if final_request:
                        # End the tool transcript with a fresh answer cue on the wire only.
                        kwargs['messages'].append({'role': 'user', 'content': (
                            'Application reminder: Research has ended. Tools are unavailable. '
                            'Give the final answer now in plain Markdown without tool calls or XML. '
                            + reminder)})
                    else:
                        system = dict(kwargs['messages'][0])
                        system['content'] += '\n\n' + reminder
                        kwargs['messages'] = [system, *kwargs['messages'][1:]]
                elif coordinator.log_result_received:
                    # Qwen requires one initial system message. Amend a copy for
                    # this follow-up only; keep instructions out of tool data/history.
                    system = dict(kwargs['messages'][0])
                    system['content'] += '\n\n' + self.feature_prompt('log-results.md')
                    kwargs['messages'] = [system, *kwargs['messages'][1:]]
                if self.tools:
                    if not coordinator.browser_used and final_request:
                        kwargs['tools'] = []
                        reminder = ('Application reminder: Tools have stopped. Give the final answer now. '
                                    'Use only confirmed results. Explain any missing access or evidence briefly. '
                                    'Do not emit tool calls or XML.')
                        if progress.read_only:
                            reminder += ' Access is limited. ' + ACCESS_INSTRUCTION
                        kwargs['messages'].append({'role': 'user', 'content': reminder})
                    elif not coordinator.browser_used and (progress.read_only or progress.notes_blocked):
                        disabled = WRITE_TOOLS if progress.read_only else {'update_contact_notes'}
                        kwargs['tools'] = [t for t in kwargs['tools'] if t['function']['name'] not in disabled]
                    if coordinator.browser_used or final_request or progress.read_only or progress.notes_blocked:
                        tokens = self.count(kwargs['messages'], tools=kwargs['tools'])
                    else:
                        tokens = self.count(kwargs['messages'])
                    if tokens + reserve >= self.capacity:
                        raise ValueError('Tool request exceeds context budget; history is unchanged.')
                    diagnostics.log(f'Tool-loop prompt budget: {tokens} tokens + {reserve} reply allowance < {self.capacity}.')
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
                    last_tool = max((i for i, m in enumerate(response) if m.role == 'function'), default=-1)
                    text = ''.join(m.content or '' for m in response[last_tool + 1:]
                                   if m.role == 'assistant' and not m.function_call)
                    delta = thought[len(reasoning):]
                    if delta:
                        diagnostics.log('Reasoning delta: ' + json.dumps(delta, ensure_ascii=False))
                    if on_delta is not None:
                        if delta:
                            on_delta('reasoning', delta)
                        if not self.tools and text[len(answer):]:
                            on_delta('answer', text[len(answer):])
                    answer, reasoning = text, thought
            except (OpenAIError, ModelServiceError, ToolServiceError, httpx.HTTPError) as error:
                raise RuntimeError(f'Local model/tool request failed: {error}') from error
        self.active_response = None
        if self.cancelled.is_set():
            raise RuntimeError('Generation cancelled.')
        if finish not in ('stop', 'length') or any(m.function_call for m in response[last_tool + 1:]):
            raise RuntimeError('Response ended without a completion status; partial reply was not kept.')
        if self.tools:
            # Buffered tool turns can contain a stray reasoning prefix in the content channel.
            if '`</think>`' in answer:
                raise RuntimeError('Ambiguous reasoning marker in the final answer.')
            if '</think>' in answer:
                answer = answer.rsplit('</think>', 1)[1].strip()
            if '<think>' in answer or not answer.strip():
                raise RuntimeError('Tool turn ended without a separate final answer.')
            restricted = not coordinator.browser_used and coordinator.progress.stopped and coordinator.progress.read_only
            if restricted and ACCESS_INSTRUCTION in ' '.join(answer.split()):
                diagnostics.log('Replaced echoed restricted lookup instruction with access notice.')
                answer = ACCESS_NOTICE
            if answer.lstrip().startswith('<tool_call>'):
                if not coordinator.browser_used and WRITE_TOOLS <= self.excluded_tools:
                    diagnostics.log('Rejected an unexecuted tool call on a no-save turn.')
                    answer = ('Memory updates were disabled for this message. I could not complete the reply. '
                              'The conversation history is still retained.')
                elif restricted:
                    diagnostics.log('Rejected unexecuted tool call after restricted lookup. Showing access notice.')
                    answer = ACCESS_NOTICE
                else:
                    raise RuntimeError('Turn ended with an unexecuted tool call instead of an answer.')
        if reasoning:
            diagnostics.log('Reasoning: ' + json.dumps(reasoning, ensure_ascii=False))
        if self.tools and answer and on_delta is not None:
            on_delta('answer', answer)
        return answer, finish
