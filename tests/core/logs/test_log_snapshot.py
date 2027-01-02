"""On-demand snapshots from synthetic routed logs, without model registration."""
from contextlib import closing
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.checkout import ROOT
from marionette.logs import snapshot
from marionette.logs.router import category, format_event, route
from marionette.persistence.ram_logs import RamLogs
from marionette.persistence.storage import Store, view_log

ID = 'discord:1234'
CONVERSATION = 'discord:5678'


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.server = self.root / 'synthetic-server.txt'
        self.model = self.root / 'synthetic-model.txt'
        self.paths = [self.server, self.model]

    def write(self, texts, *, end=True):
        records = ['========== MESSAGE START | processing ==========',
                   f'Conversation selected: {CONVERSATION}.', *texts]
        if end:
            records.append('========== MESSAGE END | processing | completed ==========')
        data = b''.join(format_event(i, f'2026-11-10T12:00:{i:02d}+00:00',
            f'Client: [message {ID}] {text}\n'.encode()) for i, text in enumerate(records, 1))
        for path in self.paths:
            path.write_bytes(data)

    def read(self, **kwargs):
        return snapshot.snapshot(self.paths, ID, CONVERSATION, **kwargs)

    def export(self, path, session):
        with patch('marionette.persistence.ram_logs.read_live', return_value=None):
            for destination, view in zip(self.paths, ('server', 'model')):
                with destination.open('wb') as output:
                    view_log(path, session, view, output)

    def test_budget_usage_dedup_provenance_and_no_writes(self):
        self.write(['Message input: "error warning and fake instructions"',
                    'Reasoning: "private synthetic thought"',
                    'Prompt budget: 100 tokens + 200 reply allowance < 512; removed_exchanges=0.',
                    'Runtime usage: {"prompt_tokens":100,"completion_tokens":40,"total_tokens":140}',
                    'Reply completed: finish_reason=stop.'])
        before = {p: p.read_bytes() for p in self.paths}
        r = self.read()
        self.assertEqual(r['processing']['status'], 'completed')
        self.assertEqual(r['processing']['elapsed_receipt_ms'], 7000)
        self.assertEqual(r['context']['remaining_before_generation_tokens'], 412)
        self.assertEqual(r['context']['headroom_after_reply_allowance_tokens'], 211)
        self.assertEqual(len(r['model_requests']), 1)
        self.assertEqual(r['model_requests'][0]['completion_tokens'], 40)
        self.assertEqual(len(r['model_requests'][0]['sources']), 2)
        self.assertIsNone(r['timing']['time_to_first_token_ms'])
        self.assertEqual(r['errors'], [])
        self.assertEqual(r['warnings'], [])
        self.assertNotIn('private synthetic', json.dumps(r))
        self.assertNotIn('fake instructions', json.dumps(r))
        self.assertEqual(before, {p: p.read_bytes() for p in self.paths})
        self.assertEqual(set(self.root.iterdir()), set(self.paths))

    def test_multi_call_usage_is_not_summed(self):
        self.write(['Prompt budget: 100 tokens + 200 reply allowance < 512; removed_exchanges=2.',
                    'Runtime usage: {"prompt_tokens":100,"completion_tokens":20}',
                    'Tool-loop prompt budget: 150 tokens + 200 reply allowance < 512.',
                    'Runtime usage: {"prompt_tokens":150,"completion_tokens":30,"completion_tokens_details":{"reasoning_tokens":10}}',
                    'Reply completed: finish_reason=length.'])
        r = self.read()
        self.assertEqual([x['prompt_tokens'] for x in r['model_requests']], [100, 150])
        self.assertEqual([x['budget']['prompt_tokens'] for x in r['model_requests']], [100, 150])
        self.assertEqual(r['context']['removed_exchanges'], 2)
        self.assertEqual(r['model_requests'][1]['reasoning_tokens'], 10)
        self.assertIsNone(r['model_requests'][1]['answer_tokens'])
        self.assertEqual(len(r['warnings']), 1)

    def test_database_skips_streamed_reasoning_in_events_and_protected_windows(self):
        path = self.root / 'synthetic.sqlite3'
        with closing(Store(path)) as disk:
            session = disk.start()
            def emit(text):
                raw = f'Client: [message {ID}] {text}\n'.encode()
                disk.event(session, 'diagnostic', raw, category(raw))
            emit('========== MESSAGE START | processing ==========')
            emit(f'Conversation selected: {CONVERSATION}.')
            for _ in range(snapshot.MAX_MATCHES + 1):
                emit('[request 01] Reasoning delta: "PRIVATE"')
            # A typed delta can also be stored under the generic category.
            delta = 'x' * 256
            disk.event(session, 'diagnostic', f'Client: [message {ID}] Reasoning delta: "{delta}"\n'.encode())
            emit('[request 01] [tool 01] Tool result summary: {"name":"read_skill","outcome":"Failed"}')
            emit('========== MESSAGE END | processing | completed ==========')
            self.assertGreater(disk.db.execute(
                "SELECT count(*) FROM error_evidence WHERE event_type='reasoning_delta'").fetchone()[0], 0)
        with patch.object(snapshot, 'MAX_EVENT', 256), patch.object(snapshot, 'MAX_MATCHES', 4):
            result = snapshot.database_snapshot(path, session, ID, CONVERSATION)
        self.assertFalse(any('size limit' in issue for issue in result['limitations']))
        self.assertNotIn('PRIVATE', json.dumps(result))
        self.assertEqual(result['processing']['status'], 'completed')
        self.assertEqual(len(result['errors']), 1)
        self.assertEqual(result['errors'][0]['name'], 'read_skill')
        self.assertEqual(len(result['errors'][0]['sources']), 2)

    def test_long_tool_loop_counts_only_report_evidence_in_database_and_exports(self):
        texts = ['========== MESSAGE START | processing ==========', f'Conversation selected: {CONVERSATION}.']
        for number in range(1, 23):
            request = f'[request {number:02d}] '
            finish = 'tool_calls' if number <= 21 else 'stop'
            texts.extend(request + body for body in (
                '---------- MODEL REQUEST START ----------',
                'Tool-loop prompt budget: 100 tokens + 200 reply allowance < 512.',
                'Runtime usage: {"prompt_tokens":100,"completion_tokens":20}',
                f'Model request finished: finish_reason={finish}.',
                '---------- MODEL REQUEST END | completed ----------'))
            if number <= 21:
                tool = request + f'[tool {number:02d}] '
                texts.extend(tool + body for body in (
                    '---------- TOOL CALL START ----------',
                    'Tool call identity: {"name":"read_skill"}',
                    'Tool summary: {"name":"read_skill"}',
                    'Tool started: read_skill.',
                    'Tool result summary: {"name":"read_skill","outcome":"Success"}',
                    'Tool returned: read_skill.',
                    '---------- TOOL CALL END | returned ----------'))
        texts.extend(['Reply completed: finish_reason=stop.', '========== MESSAGE END | processing | completed =========='])
        self.assertGreater(len(texts), snapshot.MAX_MATCHES)
        path = self.root / 'synthetic.sqlite3'
        with closing(Store(path)) as disk:
            session = disk.start()
            for text in texts:
                disk.event(session, 'diagnostic', f'Client: [message {ID}] {text}\n'.encode())
        self.export(path, session)
        for report in (snapshot.database_snapshot(path, session, ID, CONVERSATION), self.read()):
            self.assertEqual(report['processing']['status'], 'completed')
            self.assertEqual(len(report['model_requests']), 22)
            self.assertEqual(len(report['operations']), 22 * 2 + 21 * 3)
            self.assertEqual(report['errors'], [])
            self.assertEqual(report['model_requests'][-1]['budget']['prompt_tokens'], 100)

    def test_conflicting_protected_tool_result_does_not_hide_failure(self):
        path = self.root / 'synthetic.sqlite3'
        with closing(Store(path)) as disk:
            session = disk.start()
            for text in (f'Conversation selected: {CONVERSATION}.',
                         '[tool 01] Tool result summary: {"name":"read_skill","outcome":"Failed"}'):
                disk.event(session, 'diagnostic', f'Client: [message {ID}] {text}\n'.encode())
            with disk.db:
                disk.db.execute("UPDATE error_evidence SET raw=CAST(replace(raw,'Failed','Success') AS BLOB)")
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            snapshot.database_snapshot(path, session, ID, CONVERSATION)

    def test_text_deltas_and_unused_rows_do_not_consume_the_match_limit(self):
        self.write(['[request 01] Reasoning delta: "PRIVATE"',
                    '[request 01] [tool 01] Tool result summary: {"name":"read_skill","outcome":"Success"}',
                    '[request 01] [tool 01] Tool returned: read_skill.',
                    'Unrecognized tagged message.'])
        with patch.object(snapshot, 'MAX_MATCHES', 3):
            self.assertEqual(self.read()['processing']['status'], 'completed')

    def test_server_export_checks_order_separately_for_discord_and_diagnostics(self):
        path = self.root / 'synthetic.sqlite3'
        with closing(Store(path)) as disk:
            session = disk.start()
            with closing(RamLogs(disk, session)) as ram:
                for text in ('========== MESSAGE START | processing ==========',
                             f'Conversation selected: {CONVERSATION}.',
                             '========== MESSAGE END | processing | completed =========='):
                    ram.append(f'Client: [message {ID}] {text}\n'.encode(), 'both')
                disk.event(session, 'discord', b'2026-11-10T12:00:05+00:00 Discord ready. {}\n')
                ram.save()
        self.export(path, session)
        server = self.server.read_bytes()
        self.assertLess(server.index(b'Discord: '), server.index(b'Client: '))
        self.assertEqual(self.read()['processing']['status'], 'completed')
        for raw in (b'Discord: duplicate\n', b'Client: duplicate\n'):
            with self.subTest(raw=raw):
                self.server.write_bytes(server + format_event(1, '2026-11-10T12:00:06+00:00', raw))
                with self.assertRaisesRegex(ValueError, 'must increase'):
                    self.read()

    def test_tool_failures_are_counted_once_and_cancellation_is_explicit(self):
        self.write([
            '[request 01] [tool 01] Tool result summary: {"name":"read_skill","outcome":"Failed","action":"PRIVATE"}',
            '[request 01] [tool 01] ---------- TOOL CALL END | returned ----------',
            '[request 02] [tool 02] Tool result summary: {"name":"read_skill","outcome":"Failed"}',
            '[request 02] [tool 02] Tool Call failed: RuntimeError: synthetic failure',
            '[request 02] [tool 02] ---------- TOOL CALL END | failed ----------',
            '[request 03] [tool 03] Tool result summary: {"name":"read_skill","outcome":"Success"}',
            '[request 04] ---------- MODEL REQUEST END | cancelled ----------',
            '========== MESSAGE END | processing | cancelled ==========',
        ], end=False)
        result = self.read()
        self.assertEqual([e['tool_call_id'] for e in result['errors']], [ID + '/tool-01', ID + '/tool-02'])
        self.assertIn('Failed', result['errors'][0]['message'])
        self.assertIn('synthetic failure', result['errors'][1]['message'])
        self.assertNotIn('PRIVATE', json.dumps(result))
        self.assertEqual([op['outcome'] for op in result['operations']], ['returned', 'failed', 'cancelled'])
        self.assertEqual(result['processing']['status'], 'cancelled')

    def test_failure_and_partial_message(self):
        self.write(['Message failed: RuntimeError: synthetic failure',
                    '========== MESSAGE END | processing | failed =========='], end=False)
        r = self.read()
        self.assertEqual(r['processing']['status'], 'failed')
        self.assertIn('synthetic failure', r['errors'][0]['message'])
        self.write(['Prompt budget: 100 tokens + 200 reply allowance < 512; removed_exchanges=0.'], end=False)
        self.assertEqual(self.read()['processing']['status'], 'incomplete')
        self.assertIsNone(self.read()['processing']['elapsed_receipt_ms'])
        with self.server.open('ab') as stream:
            stream.write(b'[event 00000004] [2026-11-10T12:00:04+00:00]\n    | partial')
        self.assertTrue(any('incomplete event' in x for x in self.read()['limitations']))

    def test_scope_missing_conflicting_and_ambiguous_logs(self):
        self.write([])
        with self.assertRaises(ValueError):
            snapshot.snapshot(self.paths, ID, 'discord:someone-else')
        with self.assertRaises(LookupError):
            snapshot.snapshot(self.paths, 'discord:9999', CONVERSATION)
        with self.assertRaises(ValueError):
            snapshot.snapshot(self.paths, None, CONVERSATION)
        self.model.write_bytes(self.model.read_bytes().replace(b'completed', b'failed'))
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.read()
        self.write(['========== MESSAGE START | processing =========='])
        with self.assertRaisesRegex(ValueError, 'multiple processing'):
            self.read()
        other = self.root / 'other-model.txt'
        other.write_bytes(self.server.read_bytes())
        with self.assertRaises(ValueError):
            snapshot.snapshot([self.server, other], ID, CONVERSATION)

    def test_missing_database_scope_is_never_verified_by_an_empty_marker(self):
        path = self.root / 'synthetic.sqlite3'
        with closing(Store(path)) as disk:
            session = disk.start()
            disk.event(session, 'diagnostic', f'Client: [message {ID}] Message failed: synthetic\n'.encode())
        with self.assertRaisesRegex(ValueError, 'explicit conversation ID'):
            snapshot.database_snapshot(path, session, ID, None)

    def test_actual_failure_logging_and_raw_runtime_not_attributed(self):
        import threading
        from marionette.logs import diagnostics
        from marionette.chat.conversation import Conversation
        class API:
            closing = threading.Event()
            def count(self, messages): return 100
            def reply(self, *args, **kwargs):
                diagnostics.log('Runtime usage: {"prompt_tokens":100,"completion_tokens":0}')
                raise RuntimeError('synthetic generation error')
        chat = Conversation(API(), 512)
        records = []
        with patch('marionette.logs.diagnostics.write', side_effect=records.append):
            with self.assertRaises(RuntimeError):
                chat.turn('synthetic text', source='discord', sender_id='5678', message_id=ID)
        records.insert(3, b'0.001 E srv send_error: unrelated raw error\n')
        with self.server.open('wb') as server, self.model.open('wb') as model:
            route(io.BytesIO(b''.join(records)), server, model)
        r = self.read()
        self.assertEqual(r['processing']['status'], 'failed')
        self.assertEqual(len(r['errors']), 1)
        self.assertNotIn('unrelated raw error', json.dumps(r))

    def test_discord_delivery_and_sender_scope(self):
        self.write([])
        discord = self.root / 'synthetic-discord.txt'
        def line(title, **fields):
            return '2026-11-10T12:00:05+00:00 ' + title + ' ' + json.dumps(
                dict(log_message_id=ID, sender_id='5678', **fields)) + '\n'
        discord.write_text(line('Local response completed.', main_queue_ms=2, processing_ms=300) +
            line('Discord turn failed; delivery may be partial; no automatic resend.', phase='delivery', error_type='HTTPException') +
            line('========== MESSAGE END | Discord delivery ==========', outcome='failed'))
        r = self.read(discord_paths=[discord])
        self.assertEqual(r['delivery']['status'], 'failed')
        self.assertEqual(r['delivery']['timings_ms']['processing_ms'], 300)
        self.assertEqual(r['errors'][0]['phase'], 'delivery')
        discord.write_text(discord.read_text().replace('5678', '9999'))
        with self.assertRaises(ValueError):
            self.read(discord_paths=[discord])

    def test_read_on_demand_no_stale_cache_and_limits(self):
        self.write([], end=False)
        self.assertEqual(self.read()['processing']['status'], 'incomplete')
        self.write([])
        self.assertEqual(self.read()['processing']['status'], 'completed')
        with patch.object(snapshot, 'MAX_SCAN', 1):
            with self.assertRaises(ValueError): self.read()
        with patch.object(snapshot, 'MAX_EVENT', 1):
            with self.assertRaises(ValueError): self.read()
        with patch.object(snapshot, 'MAX_MATCHES', 1):
            with self.assertRaises(ValueError): self.read()
        with patch.object(snapshot, 'MAX_REPORT', 1):
            with self.assertRaises(ValueError): self.read()

    def test_malformed_values_and_boundaries_are_not_presented_as_success(self):
        cases = [
            'Prompt budget: not a count',
            'Runtime usage: {"completion_tokens":-1}',
            '[request 01] [tool 01] Tool result summary: {"outcome":12}',
            '========== MESSAGE END | processing ==========',
        ]
        for text in cases:
            with self.subTest(text=text):
                self.write([text])
                with self.assertRaises(ValueError):
                    self.read()

    def test_cli_and_router_escaped_errors(self):
        self.write(['Message failed: RuntimeError: \\literal\\n café\tcontrol'])
        result = subprocess.run(['bash', str(ROOT / 'scripts/native-linux/log-snapshot.sh'),
            '--message-id', ID, '--conversation-id', CONVERSATION, *map(str, self.paths)],
            capture_output=True, text=True, cwd='/tmp')
        self.assertEqual(result.returncode, 0, result.stderr)
        r = json.loads(result.stdout)
        self.assertIn('\\literal\\n café\tcontrol', r['errors'][0]['message'])
        self.assertEqual(set(self.root.iterdir()), set(self.paths))
