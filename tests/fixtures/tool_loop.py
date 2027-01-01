"""Run scripted tool calls with real coordination and an isolated skill library."""
import json
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch

import httpx
from openai import OpenAI

import tests.checkout
from marionette.memory.scratchpads import Scratchpads, UpdateScratchpad
from marionette.model.inference import API
from marionette.skills.library import SkillLibrary
from marionette.skills.tools import ListSkills, ReadSkill, ManageSkill
from tests.fixtures.model import response


class ToolLoop:
    def __init__(self, case):
        self.root = Path(case.enterContext(tempfile.TemporaryDirectory()))
        self.library = SkillLibrary(self.root)
        self.pads = Scratchpads()
        self.sent = []
        self.answers = []

    def turn(self, steps, *, owner=False, answer='Done.', extra=(), count=None, cancel=None, history=None):
        tools = [ListSkills(self.library, owner, 'test'), ReadSkill(self.library, owner, 'test'),
                 UpdateScratchpad(self.pads), *extra]
        if owner:
            tools.append(ManageSkill(self.library, owner, 'test'))
        api = API('http://localhost', tools=tools)
        api.count = count or MagicMock(return_value=20)
        steps = iter(steps)

        def handle(request):
            self.sent.append(json.loads(request.content))
            if len(self.sent) == cancel:
                api.cancel_reply()
            batch = next(steps, None)
            if batch is None:
                return response({'content': answer}, 'stop')
            return response({'tool_calls': [
                {'index': i, 'id': f'call_{len(self.sent)}_{i}', 'type': 'function',
                 'function': {'name': name, 'arguments': json.dumps(args)}}
                for i, (name, args) in enumerate(batch)]}, 'tool_calls')

        client = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                        http_client=httpx.Client(transport=httpx.MockTransport(handle)))
        with client, patch('marionette.model.inference.OpenAI', return_value=client), patch('marionette.logs.diagnostics.write'):
            return api.reply((history or []) + [dict(role='user', content='Test')], 1024,
                             on_delta=lambda kind, text: self.answers.append((kind, text)))
