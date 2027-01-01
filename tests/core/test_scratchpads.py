"""Temporary working-state limits and native tool-loop integration."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contacts import ContactProfiles
from marionette.memory.scratchpads import Scratchpads, UpdateScratchpad, LIMITS
from marionette.model.inference import API
from tests.fixtures.model import response


class ScratchpadTests(unittest.TestCase):
    def test_unicode_boundaries_clear_and_rejection_preserve_other_pads(self):
        pads = Scratchpads()
        tool = UpdateScratchpad(pads)
        for name, limit in LIMITS.items():
            result = json.loads(tool.call(json.dumps({'pad': name, 'content': 'é' * limit})))
            self.assertTrue(result['success'])
            before = pads.read()
            result = json.loads(tool.call(json.dumps({'pad': name, 'content': 'é' * (limit + 1)})))
            self.assertFalse(result['success'])
            self.assertEqual(pads.read(), before)
        for args in ({'pad': '../soul', 'content': 'x'}, {'pad': 'focus', 'content': 2},
                     {'pad': 'focus', 'content': '\x00'}, {'pad': 'focus'},
                     {'pad': 'focus', 'content': 'x', 'extra': True}):
            before = pads.read()
            self.assertFalse(json.loads(tool.call(json.dumps(args)))['success'])
            self.assertEqual(pads.read(), before)
        self.assertTrue(json.loads(tool.call('{"pad":"focus","content":""}'))['success'])
        self.assertEqual(pads.contents['focus'], '')
        self.assertEqual(len(pads.contents['working_space']), 3000)
        self.assertEqual(Scratchpads().contents, dict.fromkeys(LIMITS, ''))
        pads.clear()
        self.assertEqual(pads.contents, dict.fromkeys(LIMITS, ''))

    def test_tools_follow_uuid_across_discord_switches_and_linked_terminal(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        profiles = ContactProfiles(Path(temp.name) / 'contacts/profiles.json')
        owner = profiles.profiles[0]
        owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        profiles.save()
        api = API('http://localhost')
        api.count = lambda messages: 20
        conversation = Conversation(api, 8192, profiles, owner)
        sent = []
        def handle(request):
            sent.append(json.loads(request.content))
            n = len(sent)
            if n in (1, 2):
                name = 'update_scratchpad' if n == 1 else 'read_scratchpads'
                args = '{"pad":"focus","content":"Synthetic task"}' if n == 1 else '{}'
                return response({'tool_calls': [{'index': 0, 'id': f'call_{n}', 'type': 'function',
                                 'function': {'name': name, 'arguments': args}}]}, 'tool_calls')
            return response({'content': 'Done.'}, 'stop')
        def sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(handle)))

        with patch('marionette.model.inference.OpenAI', side_effect=sdk), patch('marionette.logs.diagnostics.write'):
            conversation.turn('Set your focus')
            self.assertIn('Synthetic task', sent[2]['messages'][-1]['content'])
            conversation.turn('/clear')
            conversation.turn('Review', source='discord', sender_id='456')
            self.assertNotIn('Synthetic task', json.dumps(sent[-1]))
            read, write = api.tools
            self.assertNotIn('Synthetic task', read.call('{}'))
            self.assertFalse(json.loads(read.call('{"contact_uuid":"123"}'))['success'])
            self.assertTrue(json.loads(write.call('{"pad":"focus","content":"Visitor task"}'))['success'])
            conversation.turn('Review', source='discord', sender_id='123')
            self.assertIn('Synthetic task', sent[-1]['messages'][-1]['content'])
            self.assertNotIn('Visitor task', json.dumps(sent[-1]))
            self.assertNotIn('Synthetic task', json.dumps(conversation.history))
            self.assertIn('Synthetic task', api.tools[0].call('{}'))
            conversation.turn('Review again', source='discord', sender_id='456')
            self.assertIn('Visitor task', sent[-1]['messages'][-1]['content'])
            self.assertNotIn('Synthetic task', json.dumps(sent[-1]))
            conversation.turn('Review again')
            self.assertIn('Synthetic task', sent[-1]['messages'][-1]['content'])
            conversation.finish_preparation()
        self.assertEqual({t['function']['name'] for t in sent[0]['tools']},
                         {'read_scratchpads', 'update_scratchpad'})
