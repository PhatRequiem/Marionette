"""Session adapter for local inference, exact token counts and cache preparation."""
from datetime import date
import json
import secrets
import threading

import httpx
from openai import OpenAI
from qwen_agent.llm.oai import TextChatAtOAI

from marionette.logs import diagnostics
from marionette.model import transport
from marionette.model.coordination import Coordinator
from marionette.model.prompts import PromptBuilder, template_options, wire_messages
from marionette.model.streaming import DeltaHandler, ReplyStream
from marionette.tools.registry import Selection


class API:
    wire_messages = staticmethod(wire_messages)

    def __init__(self, address: str, *, tools=()):
        self.address = address
        self.model_id = 'local'
        self.closing = threading.Event()
        self.cancelled = threading.Event()
        self.active_response = None
        self.worker = None
        self.capacity = 65536
        # Standalone adapter callers may supply explicit objects. Conversation
        # binding replaces this entire snapshot using the production registry.
        tools = tuple(tools)
        self.selection = Selection(tools, tools)
        self.system_prompt = None
        self.prompts = PromptBuilder()
        self.opener = transport.local_opener()

    def cancel_reply(self) -> None:
        self.cancelled.set()
        response = self.active_response
        if response is not None:
            try:
                response.close()
            except (OSError, RuntimeError, httpx.HTTPError):
                pass  # Cancellation flag still stops the next stream/tool boundary.

    def is_set(self) -> bool:
        # The browser stops work for either signal.
        return self.closing.is_set() or self.cancelled.is_set()

    def open(self, path: str, body: dict | None = None):
        if self.closing.is_set():
            raise RuntimeError('Session is closing.')
        return transport.open_request(self.opener, self.address + path, body)

    def json(self, path: str, body: dict | None = None) -> dict:
        with self.open(path, body) as response:
            return transport.read_json(response)

    def feature_prompt(self, filename: str) -> str:
        return self.prompts.feature(filename)

    @property
    def tools(self):
        """All sender-bound instances, including any withheld from this turn."""
        return self.selection.bound

    @property
    def turn_tools(self):
        return self.selection.effective

    def with_system(self, messages: list[dict]) -> list[dict]:
        # A rendered system message is already present on tool follow-up requests.
        if messages and messages[0]['role'] == 'system':
            return messages
        content = self.prompts.system(self.selection, self.system_prompt, date.today())
        return [{'role': 'system', 'content': content}, *messages]

    def body(self, messages: list[dict]) -> dict:
        body = {'messages': self.wire_messages(self.with_system(messages)), **template_options()}
        if self.turn_tools:
            body['tools'] = self.selection.schemas()
        return body

    def tokenize(self, prompt: str) -> list[int]:
        return self.json('/tokenize', {'content': prompt, 'add_special': True,
                                       'parse_special': True})['tokens']

    def count(self, messages: list[dict]) -> int:
        body = self.body(messages)
        prompt = self.json('/apply-template', body)['prompt']
        return len(self.tokenize(prompt))

    def prepare(self, messages: list[dict]) -> None:
        # Render with a following user turn so the template treats the last reply
        # as history (Qwen formats its final assistant turn differently).
        marker = 'MARIONETTE_NEXT_INPUT_' + secrets.token_hex(16)
        history = [*messages, {'role': 'user', 'content': marker}]
        prompt = self.json('/apply-template', self.body(history))['prompt']
        if prompt.count(marker) != 1:
            raise RuntimeError('Cannot locate next-message boundary in chat template.')
        prefix = prompt.split(marker)[0]
        tokens = self.tokenize(prefix)
        # Leave the boundary token for the real input in case tokenization merges it.
        result = self.json('/completion', {'prompt': tokens[:-1], 'n_predict': 0,
                                          'cache_prompt': True})
        diagnostics.log('Prepared cache timings: ' + json.dumps(result.get('timings', {})))

    def reply(self, messages: list[dict], reserve: int, *,
              on_delta: DeltaHandler | None = None) -> tuple[str, str]:
        messages = self.with_system(messages)
        endpoint = self.address + '/v1'
        # Marionette fits the exact rendered template, so disable Qwen-Agent trimming.
        model = TextChatAtOAI({
            'model': self.model_id, 'model_server': endpoint, 'api_key': 'EMPTY',
            'generate_cfg': {
                'use_raw_api': True, 'max_input_tokens': 0, 'max_retries': 0,
                'seed': -1, 'max_tokens': reserve, 'stream_options': {'include_usage': True},
                'extra_body': template_options(),
            },
        })
        coordinator = Coordinator(model, self.turn_tools, self.closing, cancelled=self.cancelled,
                                  objective=messages[-1]['content'])
        with OpenAI(base_url=endpoint, api_key='EMPTY', max_retries=0,
                    http_client=transport.http_client()) as client:
            stream = ReplyStream(self, client, coordinator, reserve)
            model._chat_complete_create = stream.create
            return stream.run(messages, on_delta)
