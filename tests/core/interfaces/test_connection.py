"""Shared history, serialization, and private local connection lifecycle."""
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import httpx
from openai import OpenAI
from unittest.mock import patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.interfaces import connection, terminal
from marionette.interfaces.style import COLORS
from marionette.memory.contacts import ContactProfiles
from marionette.model.inference import API


class ConnectionTests(unittest.TestCase):
    def test_blocked_request_never_logs_content_or_reaches_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            address = Path(directory) / 'chat.sock'
            logs = []
            with connection.LocalConnection(address, self.fail, logs.append, admits=lambda user: user == '123'):
                for sender in ('456', '0123'):
                    response = asyncio.run(connection.request(address, 'hidden input', sender))
                    self.assertEqual(response['finish'], 'blocked')
            self.assertFalse(logs)

    def test_bridge_never_logs_raw_payloads_during_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            address = Path(directory) / 'chat.sock'
            log = []
            def turn(*args, **kwargs):
                return 'synthetic private response', 'stop'
            with connection.LocalConnection(address, turn, log.append):
                answer = asyncio.run(connection.request(address, 'synthetic private input', '123'))
                self.assertEqual(answer['answer'], 'synthetic private response')
            self.assertTrue(log)
            self.assertNotIn('synthetic private', str(log))

    def test_separate_histories_clear_and_detach(self):
        class API:
            closing = threading.Event()
            def __init__(self):
                self.sent = []
            def count(self, messages):
                return 10
            def reply(self, messages, reserve, **kwargs):
                self.sent.append(messages.copy())
                return 'answer', 'stop'
        api = API()
        conversation = Conversation(api, 65536)
        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles = ContactProfiles(Path(directory) / 'profiles.json')
            profiles.profiles[0]['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
            conversation = Conversation(api, 65536, profiles, profiles.profiles[0])
            address = Path(directory) / 'chat.sock'
            with connection.LocalConnection(address, lambda message, sender_id, **_: conversation.turn(message, source='discord', sender_id=sender_id), lambda _: None):
                conversation.turn('terminal first', on_delta=terminal.ReplyDisplay())
                result = asyncio.run(connection.request(address, 'discord second', 123))
                self.assertEqual(result, {'answer': 'answer', 'finish': 'stop', 'timings': {}})
                conversation.turn('terminal third', on_delta=terminal.ReplyDisplay())
                self.assertEqual([m['content'].split('\n\nMessage:\n', 1)[-1] for m in api.sent[-1]],
                    ['terminal first', 'answer', 'terminal third'])
                asyncio.run(connection.request(address, '/clear', 123))
                conversation.turn('fresh terminal', on_delta=terminal.ReplyDisplay())
                self.assertEqual(len(api.sent[-1]), 5)
                self.assertTrue(api.sent[-1][-1]['content'].endswith('Message:\nfresh terminal'))
                conversation.pending.result()
            self.assertFalse(address.exists())
            self.assertFalse(api.closing.is_set())

    def test_simultaneous_inputs_never_generate_together(self):
        entered, release = threading.Event(), threading.Event()
        class API:
            closing = threading.Event()
            def __init__(self):
                self.sent = []
            def count(self, messages):
                return 10
            def reply(self, messages, reserve, **kwargs):
                self.sent.append(messages.copy())
                if len(self.sent) == 1:
                    entered.set()
                    if not release.wait(3):
                        raise RuntimeError('Test timed out')
                return 'answer', 'stop'
        api = API()
        conversation = Conversation(api, 65536)
        with patch('marionette.logs.diagnostics.log'):
            first = threading.Thread(target=conversation.turn, args=('terminal',))
            second = threading.Thread(target=conversation.turn, args=('discord',))
            first.start()
            self.assertTrue(entered.wait(2))
            second.start()
            self.assertEqual(len(api.sent), 1)
            release.set()
            first.join(3); second.join(3)
            self.assertFalse(first.is_alive() or second.is_alive())
            self.assertEqual([m['content'] for m in api.sent[-1]], ['terminal', 'answer', 'discord'])
            conversation.pending.result()

    def test_discord_display_has_sender_colors_and_only_returns_answer(self):
        api = API('http://127.0.0.1:1')
        from marionette.memory.soul import Soul
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        soul = Soul(Path(temp.name) / 'profile.json')
        soul.save('', soul.read()['revisions'][-1], name='Luna')
        conversation = Conversation(api, 65536, soul=soul)
        events = [
            {'choices': [{'delta': {'reasoning_content': 'Private thinking.'}}]},
            {'choices': [{'delta': {'content': 'Final answer.'}, 'finish_reason': 'stop'}]},
        ]
        payload = (''.join('data: ' + json.dumps(e) + '\n\n' for e in events)
                   + 'data: [DONE]\n\n').encode()
        sdk = OpenAI(base_url='http://127.0.0.1:1/v1', api_key='EMPTY',
            http_client=httpx.Client(transport=httpx.MockTransport(lambda request:
                httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=payload))))
        output = io.StringIO()
        result = []
        with patch('marionette.model.inference.OpenAI', return_value=sdk), patch.object(api, 'count', return_value=10), \
             patch('marionette.logs.diagnostics.log'), patch('sys.stdout', output), \
             patch.object(output, 'isatty', return_value=True), patch.dict(os.environ, {'TERM': 'xterm'}):
            worker = threading.Thread(target=lambda: result.append(
                conversation.submit_discord('Hello from Discord', sender_id='123')))
            worker.start()
            # Wait for the queued request without arbitrary timing assumptions.
            item = conversation.incoming.get(timeout=2)
            conversation.incoming.put(item)
            self.assertTrue(terminal.display_discord(conversation))
            worker.join(2)
            self.assertFalse(worker.is_alive())
            conversation.pending.result()
        self.assertEqual(result, [('Final answer.', 'stop')])
        rendered = output.getvalue()
        self.assertIn(COLORS['meta'] + '[Discord · ' + COLORS['ids'] + '123' + COLORS['meta'] + ']\n', rendered)
        self.assertIn(COLORS['input'] + 'Hello from Discord', rendered)
        self.assertNotIn('Private thinking.', rendered)
        self.assertNotIn('Reasoning:', rendered)
        self.assertIn(COLORS['answer_heading'] + 'Luna:\n' + COLORS['reply'] + 'Final answer.', rendered)
        self.assertEqual(conversation.history[0]['content'], 'Hello from Discord')

    def test_discord_handoff_returns_immediately_and_propagates_failure(self):
        from concurrent.futures import Future
        api = API('http://127.0.0.1:1')
        conversation = Conversation(api, 65536)
        for failure in (None, TimeoutError('generation timed out')):
            future = Future()
            if failure:
                future.set_exception(failure)
            else:
                future.set_result(('answer', 'stop'))
            with patch('marionette.chat.conversation.Future', return_value=future), \
                 patch.object(api.closing, 'wait', side_effect=AssertionError('unnecessary polling delay')):
                if failure:
                    with self.assertRaisesRegex(TimeoutError, 'generation timed out'):
                        conversation.submit_discord('test', sender_id='123')
                else:
                    self.assertEqual(conversation.submit_discord('test', sender_id='123'), ('answer', 'stop'))
        api.closing.set()
        with self.assertRaisesRegex(RuntimeError, 'Session is closing'):
            conversation.submit_discord('test', sender_id='123')
