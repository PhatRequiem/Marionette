"""Synthetic tool and streaming model responses for local Qwen-Agent tests."""
import json

import httpx
from qwen_agent.tools import BaseTool


class EchoTool(BaseTool):
    name = 'synthetic_echo'
    description = 'Returns the supplied synthetic value.'
    parameters = {'type': 'object', 'properties': {'value': {'type': 'string', 'description': 'Value'}},
                  'required': ['value']}

    def __init__(self):
        super().__init__()
        self.calls = []

    def call(self, params, **kwargs):
        value = self._verify_json_format_args(params)['value']
        self.calls.append(value)
        return 'tool result: ' + value


def response(delta, finish):
    event = {'choices': [{'delta': delta, 'finish_reason': finish}],
             'usage': {'prompt_tokens': 20, 'completion_tokens': 4, 'total_tokens': 24}}
    return httpx.Response(200, headers={'content-type': 'text/event-stream'},
        text='data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n')
