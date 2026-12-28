"""Presentation checks: consistent colors, readable messages, retained fields."""
import io
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
import log_view
from style import COLORS


class ViewTests(unittest.TestCase):
    def render(self, text, mode, colored=True):
        output = io.StringIO()
        log_view.render(io.StringIO(text), output, mode, colored)
        return output.getvalue()

    def test_connection_failure_has_readable_label_and_error_color(self):
        from log_router import format_event
        raw=b'Client: Connection event: {"source":"Synthetic","event":"request_failed","request_id":"abc"}\n'
        formatted=format_event(1,'now',raw).decode()
        result=self.render(formatted,'diagnostic')
        self.assertIn('Request failed',result)
        self.assertIn('HTTP request ID',result)
        self.assertIn(COLORS['error'],result)
        self.assertIn(b'request_failed',raw)

    def test_discord_connection_event_labels_stay_scoped_to_one_record(self):
        from log_router import format_event
        raw = b'Discord: 2026-12-28T12:00:00Z Discord event failed. {"event":"on_message"}'
        other = b'Client: Other: {"event":"on_message","request_id":"xyz"}'
        result = self.render((format_event(1, 'now', raw) + format_event(2, 'now', other)).decode(), 'diagnostic')
        self.assertIn(COLORS['error'] + '"On message"', result)
        self.assertIn('"on_message"', result)
        self.assertIn('"request_id"', result)

    def test_reasoning_view_recovers_after_malformed_event(self):
        bad = json.dumps({'kind': 'tool_summary', 'raw': 'Client: Tool summary: {'})
        good = json.dumps({'kind': 'reasoning_delta', 'raw': 'Client: Reasoning delta: "next"'})
        self.assertTrue(self.render(bad + '\n' + good, 'reasoning', False).endswith('next'))

    def test_discord_message_colors_metadata_newlines_and_controls(self):
        for role, kind in [('user', 'input'), ('assistant', 'reply')]:
            record = {'time': '2026-11-09T01:00:00-05:00', 'role': role,
                      'content': 'first\nsecond\x1b[31m', 'sender_id': '123', 'channel_id': '456',
                      'message_id': '789'}
            result = self.render(json.dumps(record) + '\n', 'discord')
            label = 'incoming sender_id' if role == 'assistant' else 'sender_id'
            self.assertIn(COLORS['data'] + f'  {label}: ', result)
            self.assertIn(COLORS['ids'] + '"123"', result)
            if role == 'assistant':
                self.assertIn(COLORS['answer_heading'] + 'ASSISTANT · Discord', result)
            self.assertIn(COLORS[kind] + 'first\nsecond\\x1b[31m', result)
            self.assertNotIn('\x1b[31m', result)
            plain = self.render(json.dumps(record) + '\n', 'discord', False)
            self.assertNotIn('\x1b', plain)
            for value in ('123', '456', '789', record['time'], role.upper(), 'first\nsecond'):
                self.assertIn(value, plain)

    def test_all_event_fields_remain_visible_and_error_is_red(self):
        fields = {'sender_id': '123', 'outgoing_message_id': '789', 'http_status': 403,
                  'discord_code': 50007, 'send_ms': 12.34, 'heartbeat_ms': None, 'chunk': 2,
                  'chunk_count': 3, 'confirmed_chunks': 1}
        text = '2026-11-09T01:00:00-05:00 Discord chunk failed. ' + json.dumps(fields) + '\n'
        result = self.render(text, 'discord')
        self.assertIn(COLORS['error'] + 'Discord chunk failed.', result)
        self.assertIn(COLORS['data'] + '  send_ms: ', result)
        self.assertIn(COLORS['timing'] + '12.34 ms', result)
        self.assertIn(COLORS['success'] + '1', result)
        self.assertIn(COLORS['muted'] + '\n2026-11-09', result)
        plain = self.render(text, 'discord', False)
        for key, value in fields.items():
            self.assertIn(f'{key}: {json.dumps(value)}', plain)

    def test_diagnostic_colors_keep_all_original_rows(self):
        original = ('[event 00000001] [time]\n'
                    '    | Client: Discord input [123]: "hello"\n'
                    '[event 00000002] [time]\n'
                    '    | Client: Discord answer: "hello back"\n'
                    '    | more answer\n'
                    '[event 00000003] [time]\n'
                    '    | "reasoning_content":"thought"\n'
                    '    | "content":"answer"\n'
                    '[event 00000004] [time]\n'
                    '    | 0.0 E srv send_error: error\n')
        result = self.render(original, 'diagnostic')
        self.assertIn(COLORS['reply'] + '    | more answer', result)
        self.assertIn(COLORS['reasoning_heading'] + '    | "reasoning_content"', result)
        self.assertIn(COLORS['answer_heading'] + '    | "content"', result)
        self.assertIn(COLORS['meta'] + '    | Client: Discord input [', result)
        self.assertIn(COLORS['input'] + '"hello"', result)
        self.assertEqual(re.sub(r'\x1b\[[0-9;]*m', '', result), original)
        self.assertEqual(self.render(original, 'diagnostic', False), original)

    def test_searchable_call_headers_have_spacing_and_boundary_color(self):
        from log_router import format_event
        raw = b'Client: [message discord:1234] [request 02] [tool 01] ---------- TOOL CALL START ----------\n'
        event = format_event(12, '2026-11-10T12:00:00+00:00', raw).decode()
        header = event.splitlines()[0]
        self.assertIn('[message discord:1234] [request 02] [tool 01] [TOOL CALL START]', header)
        colored = self.render(event, 'diagnostic')
        self.assertTrue(colored.startswith('\n' + COLORS['meta'] + header))
        self.assertEqual(self.render(event, 'diagnostic', False), '\n' + event)
