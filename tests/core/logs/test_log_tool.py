"""Qwen-Agent log access uses synthetic storage and actual framework dispatch."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

from tests.checkout import ROOT
from marionette.chat.conversation import Conversation
from marionette.logs.tool import QueryLogs
from marionette.model.inference import API
from marionette.persistence.ram_logs import LiveView, RamLogs
from marionette.persistence.storage import Store
from marionette.tools.binding import bind_turn
from marionette.tools.registry import REGISTRY, ToolSpec
from tests.fixtures.model import EchoTool, response


class LogToolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'logs.sqlite3'
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.session = self.store.start()
        self.store.message(self.session, 'discord:123', 'discord:42', None, 'discord', '42',
                           'user', 'input', 'synthetic previous input', 'received')
        for text in ('========== MESSAGE START | processing ==========',
                     '========== MESSAGE END | processing | completed =========='):
            self.store.event(self.session, 'diagnostic',
                ('Client: [message discord:123] ' + text + '\n').encode())

    def test_real_agent_round_trip_and_rebinding(self):
        api = API('http://localhost')
        api.count = lambda messages: 20
        sent = []
        form = {'lookup': 'processing', 'target': 'previous_message'}
        def transport(request):
            sent.append(json.loads(request.content))
            if len(sent) == 1:
                return response({'tool_calls': [{'index': 0, 'id': 'query_1', 'type': 'function',
                    'function': {'name': 'query_logs', 'arguments': json.dumps(form)}}]}, 'tool_calls')
            facts = json.loads(sent[-1]['messages'][-1]['content'])
            self.assertEqual(facts['message_id'], 'discord:123')
            self.assertEqual(facts['data']['outcome'], 'completed')
            self.assertEqual(sent[-1]['messages'][-1]['tool_call_id'], 'query_1')
            return response({'content': 'Your previous message completed.'}, 'stop')
        sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
            http_client=httpx.Client(transport=httpx.MockTransport(transport)))
        chat = Conversation(api, 8192, store=self.store, session_id=self.session)
        with patch('marionette.model.inference.OpenAI', return_value=sdk), patch('marionette.logs.diagnostics.write'), patch('marionette.chat.conversation.Preparation'):
            answer, finish = chat.turn('How was my previous message processed?', source='discord',
                                      sender_id='42', message_id='discord:124')
        self.assertEqual((answer, finish), ('Your previous message completed.', 'stop'))
        self.assertEqual(sent[0]['tools'][0]['function']['name'], 'query_logs')
        self.assertEqual([m['role'] for m in chat.history], ['user', 'assistant'])
        reminder = (ROOT / 'prompts/log-results.md').read_text().strip()
        self.assertNotIn(reminder, sent[0]['messages'][0]['content'])
        self.assertEqual(sent[1]['messages'][0]['content'].count(reminder), 1)
        self.assertEqual(sent[1]['messages'][0]['role'], 'system')
        self.assertNotIn(reminder, sent[1]['messages'][-1]['content'])
        self.assertNotIn(reminder, json.dumps(chat.history))
        self.assertNotIn(reminder, api.with_system(chat.history)[0]['content'])
        old = api.tools[0]
        chat.key = 'discord:99'
        bind_turn(chat, None, 'discord:999')
        self.assertIsNot(old, api.tools[0])
        denied = api.tools[0].call(json.dumps({'lookup':'processing','target':'message_id','message_id':'discord:123'}))
        self.assertEqual(json.loads(denied)['status'], 'error')
        self.assertNotIn(str(self.path), denied)

    def test_error_details_do_not_disclose_exception_text(self):
        self.store.event(self.session, 'diagnostic',
                         b'Client: [message discord:123] Message failed: private exception\n')
        tool = QueryLogs(database=self.path, session=self.session, conversation='discord:42', live=False)
        answer = tool.call(json.dumps({'lookup':'errors', 'target':'message_id', 'message_id':'discord:123'}))
        self.assertNotIn('private exception', answer)
        self.assertEqual(json.loads(answer)['data']['failures'][0]['component'], 'message')

    def test_long_tool_loop_with_mixed_discord_and_live_then_saved_evidence(self):
        ram = RamLogs(self.store, self.session)
        self.addCleanup(ram.close)
        view = LiveView(ram, self.path)
        self.addCleanup(view.close)
        echo = EchoTool()
        spec = ToolSpec(lambda ctx: echo, lambda ctx: True, 'synthetic', 'Test dispatch',
                        owner_only=False, writes=False, external=False)
        api = API('http://localhost')
        api.count = lambda messages: 20
        chat = Conversation(api, 8192, store=self.store, session_id=self.session)

        def transport(request):
            n = len(echo.calls) + 1
            if n > 21:
                return response({'content': 'Finished.'}, 'stop')
            return response({'tool_calls': [{'index': 0, 'id': f'call_{n}', 'type': 'function',
                            'function': {'name': echo.name, 'arguments': json.dumps({'value': str(n)})}}]},
                            'tool_calls')

        sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                     http_client=httpx.Client(transport=httpx.MockTransport(transport)))
        with sdk, patch.dict(REGISTRY, {echo.name: spec}), patch('marionette.model.inference.OpenAI', return_value=sdk), \
                patch('marionette.logs.diagnostics.write', lambda raw: ram.append(raw, 'both')):
            self.assertEqual(chat.turn('test', source='discord', sender_id='42', message_id='discord:124')[1], 'stop')
            chat.finish_preparation()
        self.assertEqual(len(echo.calls), 21)
        self.assertGreater(ram.memory.db.execute('SELECT count(*) FROM events').fetchone()[0], 256)
        fields = dict(log_message_id='discord:124', sender_id='42')
        self.store.event(self.session, 'discord', json.dumps(dict(fields, text='PRIVATE {bad json}')).encode())
        for title, extra in [('Discord turn started.', dict(adapter_queue_ms=5)),
                             ('Local response completed.', dict(processing_ms=1000)),
                             ('Discord chunk sent.', dict(kind='answer')),
                             ('========== MESSAGE END | Discord delivery ==========', dict(outcome='delivered'))]:
            self.store.event(self.session, 'discord',
                             f'2026-12-31T00:00:00Z {title} {json.dumps(fields | extra)}\n'.encode())
        for live in (True, False):
            tool = QueryLogs(database=self.path, session=self.session, conversation=chat.key, live=live)
            def query(lookup):
                answer = tool.call(json.dumps(dict(lookup=lookup, target='message_id', message_id='discord:124')))
                self.assertNotIn('PRIVATE', answer)
                return json.loads(answer)
            processing = query('processing')
            self.assertEqual(processing['status'], 'ok')
            self.assertEqual(len(processing['data']['tools']), 21)
            delivery = query('delivery')['data']
            self.assertEqual((delivery['outcome'], delivery['chunks_sent']), ('delivered', 1))
            self.assertEqual(delivery['timings_ms'], dict(adapter_queue_ms=5, processing_ms=1000))
            self.assertEqual(query('errors')['status'], 'no_matches')
            if live:
                self.assertEqual(self.store.db.execute(
                    "SELECT count(*) FROM events WHERE message_id='discord:124' AND stream='diagnostic'").fetchone()[0], 0)
                ram.save()

    def test_extra_fields_cannot_override_bound_scope(self):
        tool = QueryLogs(database=self.path, session=self.session, conversation='discord:99', live=False)
        for extra in ({}, {'conversation':'discord:42'}, {'database':str(self.path)}, {'sql':'SELECT * FROM messages'}):
            result = tool.call(json.dumps({'lookup':'errors','target':'message_id','message_id':'discord:123',**extra}))
            self.assertEqual(json.loads(result)['status'], 'error')

    def test_setup_and_status_use_bound_sources(self):
        tool = QueryLogs(datasheet='synthetic-sheet', socket_path='synthetic-socket')
        with patch('marionette.logs.tool.handle', return_value={'status':'ok'}) as handler:
            for form in ({'lookup':'setup','target':'startup'}, {'lookup':'status','target':'current'}):
                self.assertEqual(json.loads(tool.call(json.dumps(form)))['status'], 'ok')
                handler.assert_called_with(form, datasheet='synthetic-sheet', socket_path='synthetic-socket')
