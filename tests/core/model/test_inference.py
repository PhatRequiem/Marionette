"""Inference streaming can feed another interface without terminal output."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import httpx
from openai import OpenAI

import tests.checkout
from marionette.model.inference import API


def streaming_client(events):
    payload = (''.join('data: ' + json.dumps(e) + '\n\n' for e in events)
               + 'data: [DONE]\n\n').encode()
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, headers={'content-type': 'text/event-stream'}, content=payload))
    return OpenAI(base_url='http://127.0.0.1:1/v1', api_key='EMPTY',
                  http_client=httpx.Client(transport=transport))


class InferenceTests(unittest.TestCase):
    def test_stream_callback_preserves_order_and_separates_reasoning(self):
        events = [
            {'choices': [{'delta': {'reasoning_content': 'Check '}}]},
            {'choices': [{'delta': {'reasoning_content': 'this.', 'content': 'An'}}]},
            {'choices': [{'delta': {'content': 'swer.'}, 'finish_reason': 'stop'}]},
        ]
        sdk = streaming_client(events)
        api = API('http://127.0.0.1:1')
        received = []
        with patch('marionette.model.inference.OpenAI', return_value=sdk), patch('marionette.logs.diagnostics.log'), patch('sys.stdout', new_callable=io.StringIO) as output:
            result = api.reply([{'role': 'user', 'content': 'Test'}], 100,
                               on_delta=lambda phase, text: received.append((phase, text)))
        self.assertEqual(received, [('reasoning', 'Check '), ('reasoning', 'this.'),
                                    ('answer', 'An'), ('answer', 'swer.')])
        self.assertEqual(result, ('Answer.', 'stop'))
        self.assertEqual(output.getvalue(), '')

    def test_interrupted_stream_releases_response_before_next_reply(self):
        api = API('http://127.0.0.1:1')
        partial = streaming_client([{'choices': [{'delta': {'content': 'Cut short'}}]}])
        complete = streaming_client([{'choices': [{'delta': {'content': 'Done'}, 'finish_reason': 'stop'}]}])
        messages = [{'role': 'user', 'content': 'Test'}]
        with (patch('marionette.model.inference.OpenAI', side_effect=[partial, complete]),
              patch('marionette.logs.diagnostics.log')):
            with self.assertRaisesRegex(RuntimeError, 'completion status'):
                api.reply(messages, 100)
            self.assertIsNone(api.active_response)
            self.assertEqual(api.reply(messages, 100), ('Done', 'stop'))
            self.assertIsNone(api.active_response)

    def test_disconnected_read_is_a_failure_unless_the_active_request_was_cancelled(self):
        api = API('http://127.0.0.1:1')

        class DroppedRead(httpx.SyncByteStream):
            def __iter__(self):
                yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
                if cancel:
                    api.cancel_reply()
                raise httpx.ReadError('disconnected')

        for cancel in (False, True):
            transport = httpx.MockTransport(lambda request: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, stream=DroppedRead()))
            sdk = OpenAI(base_url=api.address + '/v1', api_key='EMPTY',
                         http_client=httpx.Client(transport=transport))
            records = []
            with (self.subTest(cancel=cancel),
                  patch('marionette.model.inference.OpenAI', return_value=sdk),
                  patch('marionette.logs.diagnostics.write', side_effect=records.append),
                  self.assertRaises(RuntimeError)):
                api.reply([{'role': 'user', 'content': 'Test'}], 100)
            self.assertIsNone(api.active_response)
            self.assertEqual(b'Model Request failed:' in b''.join(records), not cancel)
            self.assertIn(b'END | cancelled' if cancel else b'END | failed', records[-1])

    def test_local_http_and_json_errors_release_the_response(self):
        api = API('http://127.0.0.1:1')
        body = io.BytesIO(b'synthetic failure')
        failure = HTTPError(api.address, 503, 'Unavailable', {}, body)
        response = io.BytesIO(b'{"error": "invalid prompt"}')
        with patch.object(api.opener, 'open', side_effect=[failure, response]):
            with self.assertRaisesRegex(RuntimeError, 'HTTP 503: synthetic failure'):
                api.tokenize('Test')
            self.assertTrue(body.closed)
            with self.assertRaisesRegex(RuntimeError, 'invalid prompt'):
                api.tokenize('Test')
            self.assertTrue(response.closed)
