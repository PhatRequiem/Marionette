"""Request-form handler tests use isolated synthetic data and sockets."""
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from tests.checkout import ROOT
from marionette.chat.conversation import Conversation
from marionette.interfaces.connection import LocalConnection
from marionette.logs.query import handle, validate, records
from marionette.logs.snapshot import database_snapshot
from marionette.logs.tool import QueryLogs
from marionette.model.tool_results import ToolEvidence
from marionette.persistence.ram_logs import RamLogs, LiveView
from marionette.persistence.storage import Store


class QueryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.path=self.root/'logs.sqlite3'
        self.store=Store(self.path);self.addCleanup(self.store.close)
        self.session=self.store.start();self.conversation='discord:42';self.identifier='discord:123'
        self.store.message(self.session,self.identifier,self.conversation,None,'discord','42','user','input','SECRET USER TEXT','received')
        self.args=dict(database=self.path,session=self.session,conversation=self.conversation,live=False)

    def event(self,text):
        return self.store.event(self.session,'diagnostic',('Client: [message discord:123] '+text+'\n').encode())

    def query(self,lookup,**kwargs):
        return handle({'lookup':lookup,'target':'message_id','message_id':self.identifier},**(self.args|kwargs))

    def test_cancelled_turn_keeps_explicit_outcome_in_queries_and_snapshots(self):
        api = Mock(closing=threading.Event(), cancelled=threading.Event())
        api.count.return_value = 20
        def cancel(*args, **kwargs):
            api.cancelled.set()
            raise RuntimeError('Generation cancelled.')
        api.reply.side_effect = cancel
        chat = Conversation(api, 8192)
        def record(raw):
            self.store.event(self.session, 'diagnostic', raw)
        with patch('marionette.logs.diagnostics.write', side_effect=record):
            _, finish = chat.turn('test', source='discord', sender_id='42', message_id=self.identifier)
        self.assertEqual(finish, 'cancelled')
        self.assertEqual(chat.history, [])
        self.assertEqual(self.store.db.execute(
            "SELECT count(*) FROM events WHERE event_type='processing_end'").fetchone()[0], 1)
        result = self.query('processing')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['data']['outcome'], 'cancelled')
        self.assertIsNone(result['data']['finish_reason'])
        snapshot = database_snapshot(self.path, self.session, self.identifier, self.conversation)
        self.assertEqual(snapshot['processing']['status'], 'cancelled')

    def test_failed_tool_summary_alone_is_an_error(self):
        self.event('[request 01] [tool 01] Tool result summary: {"name":"update_soul","outcome":"Failed"}')
        self.assertEqual(self.query('errors')['data']['failures'][0]['component'],'tool')
        self.event('[request 01] [tool 01] Tool Call failed: synthetic failure')
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM failures WHERE component='tool'").fetchone()[0],1)

    def test_failed_retries_require_matching_current_read_back(self):
        tracker = ToolEvidence()
        def call(number, name, result, *, target='private-skill', **args):
            fields = dict(name=target, **args)
            facts = tracker.facts(name, json.dumps(fields), json.dumps(result), number)
            summary = dict(name=name, **facts)
            if name == 'manage_skill':
                summary['action'] = 'patch'
            self.assertNotIn('private', json.dumps(summary))
            self.event(f'[request {number:02d}] [tool {number:02d}] Tool result summary: ' + json.dumps(summary))

        def report():
            tool = QueryLogs(**self.args)
            answer = tool.call(json.dumps(dict(lookup='errors', target='message_id', message_id=self.identifier)))
            self.assertNotIn('private', answer)
            return json.loads(answer)['data']['tool_failures'][0]

        conflict = dict(success=False, error='Missing or stale revision. Read the current skill first.')
        call(1, 'manage_skill', conflict)
        call(2, 'manage_skill', conflict, revision=1)
        call(3, 'manage_skill', dict(success=False, error='private exception'), revision=1)
        call(4, 'manage_skill', dict(success=True, changed=True, name='other', revision=3), target='other')
        call(5, 'read_skill', dict(success=True, name='other', revision=3), target='other')
        self.assertEqual(report()['attempts'], 3)
        self.assertFalse(report()['later_success'])
        saved = dict(success=True, name='private-skill', revision=3, changed=True)
        call(6, 'manage_skill', saved, revision=2)
        call(7, 'read_skill', saved, revision=3)  # Archived read.
        call(8, 'read_skill', dict(saved, revision=4))
        self.assertEqual(report()['recovery'], 'unconfirmed')
        call(9, 'read_skill', saved)
        summary = report()
        self.assertEqual(summary['tool'], 'manage_skill')
        self.assertEqual(summary['action'], 'patch')
        self.assertEqual(summary['attempts'], 4)
        self.assertEqual(summary['reasons'], {'revision_missing': 1, 'revision_mismatch': 1, 'unknown': 1})
        self.assertEqual(summary['failed_attempts'], 3)
        self.assertEqual(summary['confirmed_changes'], 1)
        self.assertTrue(summary['later_success'])
        self.assertEqual(summary['recovery'], 'revision_read_back')
        self.assertIn('omitted', self.query('errors')['field_meanings']['revision_missing'])
        self.assertIn('revision_read_back', self.query('errors')['field_meanings'])
        self.assertEqual(self.query('processing')['data']['tools'][1]['reason'], 'revision_mismatch')
        call(10, 'manage_skill', conflict)
        call(11, 'manage_skill', dict(saved, changed=False))
        self.assertEqual(report()['recovery'], 'unconfirmed')
        self.assertNotIn('revision_read_back', self.query('errors')['field_meanings'])
        self.assertFalse(report()['later_success'])
        self.assertEqual(report()['confirmed_changes'], 1)

    def test_legacy_and_unrecognized_facts_cannot_establish_recovery(self):
        self.event('[request 01] [tool 01] Tool result summary: '
                   '{"name":"manage_skill","outcome":"Failed","reason":"SECRET","action":"SECRET"}')
        self.event('[request 02] [tool 02] Tool result summary: {"name":"manage_skill","outcome":"Success"}')
        report = self.query('errors')['data']['tool_failures'][0]
        self.assertEqual(report['reasons'], {'unknown': 1})
        self.assertIsNone(report['action'])
        self.assertFalse(report['later_success'])
        self.assertNotIn('SECRET', json.dumps(report))

    def test_cross_action_skill_repair_and_unrelated_pad_success(self):
        def result(number, name, **extra):
            raw = json.dumps(dict(name=name, **extra))
            self.event(f'[request {number:02}] [tool {number:02}] Tool result summary: {raw}')
        result(1, 'read_skill', outcome='Success', skill_number=1, current_read=True)
        result(2, 'manage_skill', action='patch', skill_number=1, outcome='Failed', reason='patch_match_count')
        result(3, 'manage_skill', action='edit', skill_number=1, outcome='Success', changed=True)
        result(4, 'read_skill', outcome='Success', skill_number=1, current_read=True, read_back_tool=3)
        result(5, 'update_scratchpad', action='focus', pad_scope='contact', outcome='Failed')
        result(6, 'update_scratchpad', action='focus', pad_scope='personal', outcome='Success', changed=True)
        data = self.query('errors')
        skill, pad = data['data']['tool_failures']
        self.assertEqual(skill['attempts_by_action'], {'patch': 1, 'edit': 1})
        self.assertEqual(skill['recovery'], 'revision_read_back')
        self.assertEqual(skill['confirmed_changes'], 1)
        self.assertEqual([skill[key] for key in ('prior_read_event_id', 'first_failure_event_id',
                                                  'last_change_event_id', 'read_back_event_id')],
                         [e['event_id'] for e in data['evidence'][:4]])
        self.assertEqual((pad['attempts'], pad['confirmed_changes'], pad['later_success']), (1, 0, False))
        result(7, 'manage_skill', action='edit', skill_number=1, outcome='Success', changed=True)
        self.assertEqual(self.query('errors')['data']['tool_failures'][0]['recovery'], 'unconfirmed')

    def test_protected_duplicates_do_not_use_up_the_event_limit(self):
        for number in range(245):
            self.event(f'[request {number:02d}] Runtime usage: {{"prompt_tokens":1}}')
        self.event('Message failed: test')
        self.assertEqual(len(records(self.store.db, self.session, self.identifier, lookup='processing')), 245)
        self.assertGreater(self.store.db.execute('SELECT count(*) FROM error_evidence').fetchone()[0], 11)
        with self.assertRaisesRegex(ValueError, 'Invalid message lookup'):
            records(self.store.db, self.session, self.identifier, lookup='setup')

    def test_copies_count_once_and_conflicting_raw_evidence_is_rejected(self):
        self.event('Message failed: ' + 'x' * 600_000)
        report = self.query('errors')
        self.assertEqual(len(report['data']['failures']), 1)
        with self.store.db:
            self.store.db.execute("UPDATE error_evidence SET raw=?, event_type='reasoning'", (b'conflict',))
        with self.assertRaisesRegex(ValueError, 'Conflicting copies'):
            self.query('errors')

    def test_truncated_failure_and_legacy_headers(self):
        self.event('Message failed: ' + 'x' * 1_100_000)
        with self.assertRaisesRegex(ValueError, 'exceeds query limits'):
            self.query('errors')
        with self.store.db:
            self.store.db.execute('DELETE FROM events')
        result = self.query('errors')
        self.assertIn('Truncated protected evidence excluded.', result['limitations'])
        self.assertEqual(result['status'], 'no_matches')
        self.event('Discord local request failed: test')
        self.event('========== MESSAGE START | processing ==========')
        self.event('========== MESSAGE END | processing | completed ==========')
        with self.store.db:
            self.store.db.execute('UPDATE events SET event_type=NULL')
        self.assertEqual(self.query('processing')['data']['outcome'], 'completed')
        self.assertEqual(self.query('errors')['data']['failures'][0]['component'], 'bridge')
        with patch('marionette.logs.evidence.schema_version', return_value=1):
            legacy = records(self.store.db, self.session, self.identifier, lookup='processing')
            self.assertEqual(len(legacy), 2)

    def test_limits_apply_to_relevant_rows_and_preserve_discord_scope(self):
        for number in range(257):
            self.event(f'[request {number:02d}] Runtime usage: {{}}')
        self.event('Reasoning: ' + 'x' * 1_100_000)
        with self.assertRaisesRegex(ValueError, 'exceeds query limits'):
            self.query('processing')
        fields = dict(log_message_id=self.identifier, sender_id='42', phase='local_response')
        self.store.event(self.session, 'discord',
                         ('2026-12-31T00:00:00Z Discord turn failed; test ' + json.dumps(fields)).encode())
        self.assertEqual(self.query('errors')['data']['failures'][0]['component'], 'bridge')
        fields['sender_id'] = '43'
        self.store.event(self.session, 'discord',
                         ('2026-12-31T00:00:01Z Discord turn failed; test ' + json.dumps(fields)).encode())
        for lookup in ('delivery', 'errors'):
            with self.assertRaisesRegex(ValueError, 'sender'):
                self.query(lookup)

    def test_processing_scoped_and_no_conversation_prose(self):
        self.event('========== MESSAGE START | processing ==========')
        self.event('Prompt budget: 100 tokens + 200 reply allowance < 1000; removed_exchanges=0.')
        self.event('Message input: "SECRET USER TEXT"')
        self.event('[request 01] Runtime usage: {"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}')
        self.event('[request 01] [tool 01] Tool call identity: {"name":"update_soul"}')
        self.event('Reply completed: finish_reason=stop.')
        self.event('========== MESSAGE END | processing | completed ==========')
        report=self.query('processing')
        self.assertEqual(report['data']['outcome'],'completed')
        self.assertEqual(report['data']['requests'][0]['total_tokens'],120)
        self.assertEqual(report['data']['tools'][0]['name'],'update_soul')
        self.assertNotIn('SECRET',json.dumps(report))
        with self.assertRaises(ValueError):self.query('processing',conversation='discord:99')

    def test_token_totals_separate_repeated_inputs_from_generated_tokens(self):
        for number, prompt, completion in [('01',1815,77),('02',3231,192)]:
            self.event(f'[request {number}] Runtime usage: '+json.dumps({'prompt_tokens':prompt,'completion_tokens':completion,'total_tokens':prompt+completion}))
        result=self.query('processing')
        totals=result['data']['recorded_token_totals']
        self.assertEqual(totals,{'usage_records':2,'input_tokens_summed':5046,'generated_tokens_including_reasoning':269})
        self.assertEqual(result['status'],'partial')
        self.assertIn('not unique context',result['field_meanings']['recorded_token_totals'])
        self.assertIn('Incoming user',result['message_id_meaning'])
        self.event('[request 03] Runtime usage: {"prompt_tokens":20}')
        self.assertIsNone(self.query('processing')['data']['recorded_token_totals']['generated_tokens_including_reasoning'])
        self.event('[request 03] Runtime usage: {"prompt_tokens":20}')
        with self.assertRaisesRegex(ValueError,'Repeated request usage'):self.query('processing')

    def test_delivery_timer_does_not_turn_failure_into_success(self):
        for title, extra in [('Local response completed.',{'processing_ms':3858.42,'local_response_ms':3948.21}),
                             ('Discord answer delivered.',{'total_ms':4350.13}),
                             ('Discord turn failed; synthetic notice failure',{'total_ms':4500})]:
            self.store.event(self.session,'discord',('2026-11-11T00:00:00+00:00 '+title+' '+json.dumps({'log_message_id':self.identifier,'sender_id':'42',**extra})+'\n').encode())
        result=self.query('delivery')
        timings=result['data']['timings_ms']
        self.assertEqual(timings['receipt_to_delivery_ms'],4350.13)
        self.assertEqual(timings['receipt_to_failure_ms'],4500)
        self.assertNotIn('total_ms',timings)
        self.assertEqual(result['data']['outcome'],'unknown')
        self.assertIn('not send-only',result['field_meanings']['receipt_to_delivery_ms'])

    def test_empty_usage_is_unknown_not_zero(self):
        totals=self.query('processing')['data']['recorded_token_totals']
        self.assertIsNone(totals['input_tokens_summed'])
        self.assertIsNone(totals['generated_tokens_including_reasoning'])

    def test_previous_is_relative_to_trigger_and_same_conversation(self):
        self.store.message(self.session,'discord:124','discord:99',None,'discord','99','user','input','OTHER','received')
        self.store.message(self.session,'discord:125',self.conversation,None,'discord','42','user','input','trigger','received')
        form={'lookup':'errors','target':'previous_message'}
        result=handle(form,**self.args,before_message_id='discord:125')
        self.assertEqual(result['message_id'],self.identifier)
        with self.assertRaises(ValueError):handle(form,**self.args)
        self.assertEqual(handle(form,**self.args,before_message_id=self.identifier)['status'],'unavailable')

    def test_delivery_and_errors_from_saved_discord(self):
        for title,extra in [('Discord chunk sent.',{'kind':'answer','outgoing_message_id':'999'}),
                            ('========== MESSAGE END | Discord delivery ==========',{'outcome':'delivered','total_ms':50})]:
            fields={'log_message_id':self.identifier,'sender_id':'42',**extra}
            raw=('2026-11-11T00:00:00+00:00 '+title+' '+json.dumps(fields)+'\n').encode()
            self.store.event(self.session,'discord',raw)
        result=self.query('delivery')
        self.assertEqual(result['data']['outcome'],'delivered')
        self.assertEqual(result['data']['chunks_sent'],1)
        self.assertEqual(self.query('errors')['status'],'no_matches')
        self.event('Message failed: RuntimeError: synthetic failure')
        errors=self.query('errors')
        self.assertEqual(len(errors['data']['failures']),1) # events + protected copy merged
        self.assertIn('synthetic failure',errors['data']['failures'][0]['detail'])

    def test_unknown_is_not_failure_and_bad_requests_fail(self):
        self.assertEqual(self.query('delivery')['data']['outcome'],'unknown')
        self.assertEqual(self.query('processing')['status'],'unavailable')
        for form in ({'lookup':'status','target':'startup'}, {'lookup':'status','target':'current','sql':'DROP TABLE events'},
                     {'lookup':'errors','target':'message_id'},
                     {'lookup':'errors','target':'message_id','message_id':None},
                     {'lookup':'errors','target':'message_id','message_id':'discord:123\n'}, {'lookup':[],'target':'current'}):
            with self.assertRaises(ValueError):validate(form)

    def test_live_ram_evidence_without_disk_payload_write(self):
        ram=RamLogs(self.store,self.session);self.addCleanup(ram.close)
        view=LiveView(ram,self.path);self.addCleanup(view.close)
        for text in ('========== MESSAGE START | processing ==========','========== MESSAGE END | processing | completed =========='):
            ram.append(('Client: [message discord:123] '+text+'\n').encode(),'both')
        result=self.query('processing',live=True)
        self.assertEqual(result['data']['outcome'],'completed')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM events').fetchone()[0],0)

    def test_ambiguous_conversation_scope_rejected_before_live_lookup(self):
        self.store.message(self.session, self.identifier, 'discord:99', None, 'discord', '99',
                           'user', 'input', 'Another conversation', 'received')
        with patch('marionette.persistence.ram_logs.read_live') as read:
            with self.assertRaisesRegex(ValueError, 'outside the bound conversation'):
                self.query('processing', live=True)
            read.assert_not_called()

    def test_repeated_input_cannot_merge_turn_local_skill_numbers(self):
        self.store.message(self.session, self.identifier, self.conversation, None, 'discord', '42',
                           'user', 'input', 'Second attempt', 'received')
        with self.assertRaisesRegex(ValueError, 'Repeated message input'):
            self.query('errors')

    def test_processing_cites_the_result_event_and_rejects_malformed_usage(self):
        self.event('[request 01] [tool 01] Tool call identity: {"name":"manage_skill"}')
        self.event('[request 01] [tool 01] Tool result summary: {"name":"manage_skill","outcome":"Success"}')
        tool = self.query('processing')['data']['tools'][0]
        self.assertEqual(tool['event_id'], tool['evidence'][1]['event_id'])
        self.assertNotEqual(tool['event_id'], tool['evidence'][0]['event_id'])
        self.event('[request 01] Runtime usage: ' + '[' * 2000 + ']' * 2000)
        with self.assertRaisesRegex(ValueError, 'Malformed token usage'):
            self.query('processing')

    def test_reset_between_saved_and_live_reads_invalidates_both(self):
        self.event('========== MESSAGE START | processing ==========')

        def reset_during_read(*args, **kwargs):
            generation = self.store.generation
            self.store.reset_memory(self.session, 'new-generation')
            return 0, json.dumps({'generation': generation, 'events': []}).encode()

        with patch('marionette.persistence.ram_logs.read_live', side_effect=reset_during_read):
            with self.assertRaisesRegex(ValueError, 'Memory reset during query'):
                self.query('processing', live=True)

    def test_operator_saved_query_and_input_limit(self):
        self.event('========== MESSAGE START | processing ==========')
        self.event('========== MESSAGE END | processing | completed ==========')
        command = [ROOT / 'scripts/native-linux/log-query.sh', '--database', self.path,
                   '--session', self.session, '--conversation', self.conversation, '--saved-only']
        form = {'lookup': 'processing', 'target': 'message_id', 'message_id': self.identifier}
        result = subprocess.run(command, input=json.dumps(form), capture_output=True, text=True, check=True)
        report = json.loads(result.stdout)
        self.assertEqual(report['data']['outcome'], 'completed')
        self.assertNotIn('SECRET USER TEXT', result.stdout)
        oversized = subprocess.run(command, input=' ' * 4097, capture_output=True, text=True)
        self.assertEqual(oversized.returncode, 1)
        self.assertEqual(json.loads(oversized.stdout), {'status': 'error', 'error': 'Request exceeds 4 KiB.'})

    def test_status_fresh_probe_and_unavailable(self):
        path=self.root/'chat.sock'
        expected={'model_server':'online','discord':'unknown','tools':['synthetic_tool'],'processing':'idle','observed_at':'2026-11-11T00:00:00+00:00'}
        def no_turn(*args,**kwargs):raise AssertionError('Status must not invoke a model turn')
        with LocalConnection(path,no_turn,lambda _:None,status=lambda:expected):
            result=handle({'lookup':'status','target':'current'},socket_path=path)
            self.assertEqual(result['data'],expected)
            self.assertEqual(result['status'],'partial')
        self.assertEqual(handle({'lookup':'status','target':'current'},socket_path=path)['data']['model_server'],'unknown')

    def test_setup_uses_only_marked_section(self):
        path=self.root/'setup.md'
        path.write_text('SECRET OUTSIDE\n<!-- startup-observations:start -->\nUpdated (UTC): 2026-11-11T00:00:00+00:00\n| Fact | Value | Evidence |\n|---|---|---|\n| Model | Synthetic | Runtime |\n| Runtime version | 0.9.0-dev | Runtime --version |\n<!-- startup-observations:end -->\n')
        result=handle({'lookup':'setup','target':'startup'},datasheet=path)
        self.assertEqual(result['data']['fields'][0],{'name':'Model','value':'Synthetic','source':'Runtime'})
        self.assertEqual(result['data']['fields'][1]['name'],'llama.cpp runtime version')
        self.assertNotIn('SECRET',json.dumps(result))

    def test_bounded_evidence_and_conflicting_endings(self):
        self.event('========== MESSAGE END | processing | completed ==========')
        self.event('========== MESSAGE END | processing | failed ==========')
        with self.assertRaises(ValueError):self.query('processing')
        self.store.event(self.session,'diagnostic',b'Client: [message discord:123] '+b'x'*(1024*1024))
        with self.assertRaises(ValueError):records(self.store.db,self.session,self.identifier)


class DiscordStatusTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_discord_states_without_model_or_gateway(self):
        import asyncio
        from marionette.interfaces.operator_status import start,probe
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'chat.sock';bot=Mock()
            bot.is_closed.return_value=False;bot.is_ready.return_value=True
            server=await start(bot,path)
            try:
                self.assertEqual((await asyncio.to_thread(probe,path))['discord'],'online')
                bot.is_ready.return_value=False
                self.assertEqual((await asyncio.to_thread(probe,path))['discord'],'connecting')
                bot.is_closed.return_value=True
                self.assertEqual((await asyncio.to_thread(probe,path))['discord'],'offline')
            finally:
                server.close();await server.wait_closed()
            self.assertIsNone(await asyncio.to_thread(probe,path))


class DiscordStopControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_endpoint_and_status_share_existing_process(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock
        from marionette.interfaces.operator_status import start, probe, request_stop
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'chat.sock'
            bot=Mock()
            bot.is_closed.return_value=False
            bot.is_ready.return_value=True
            bot.close=AsyncMock()
            server=await start(bot,path)
            try:
                self.assertEqual((await asyncio.to_thread(probe,path))['discord'],'online')
                bot.close.assert_not_called()
                self.assertTrue(await asyncio.to_thread(request_stop,path))
                await asyncio.sleep(0)
                bot.close.assert_awaited_once()
            finally:
                server.close()
                await server.wait_closed()
