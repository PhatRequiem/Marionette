"""Exercise the native tool loop with temporary profiles and synthetic responses."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx
from openai import OpenAI

from test_coordination import API, EchoTool, response
from scratchpads import ReadScratchpads, Scratchpads, UpdateScratchpad
from skills import SkillLibrary
from skill_tools import ListSkills, ReadSkill, ManageSkill


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.library = SkillLibrary(Path(temp.name))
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
        with patch('inference.OpenAI', return_value=client), patch('diagnostics.write'):
            return api.reply((history or []) + [dict(role='user', content='Test')], 1024,
                             on_delta=lambda kind, text: self.answers.append((kind, text)))

    def test_guest_failed_reads_preserve_legitimate_current_sender_actions(self):
        missing = ('read_skill', {'name': 'private-procedure'})
        edit = ('update_scratchpad', dict(pad='focus', content='Own task'))
        self.turn([[missing]] * 4 + [[missing, edit]])
        self.assertEqual(self.pads.contents['focus'], 'Own task')
        for body in self.sent:
            self.assertNotIn('manage_skill', {t['function']['name'] for t in body['tools']})
        self.assertIn('Reassess', self.sent[4]['messages'][0]['content'])

    def test_owner_can_learn_after_misses(self):
        searches = [[('list_skills', dict(query=f'missing-{n}'))] for n in range(5)]
        create = dict(action='create', name='route-review', description='Inspect routes', content='Check lengths.')
        self.turn(searches + [[('manage_skill', create)]], owner=True)
        self.assertEqual(self.library.read('route-review', owner=True)['content'], create['content'])

    def test_unlimited_requests_with_compaction_and_repeated_observations(self):
        reads = [[('read_skill', dict(name='tool-usage'))]] * 104
        write = [('update_scratchpad', dict(pad='focus', content='Keep this task'))]
        history = [dict(role='user', content='Older request'), dict(role='assistant', content='Earlier answer')]
        def count(messages):
            return 65536 if len(messages) > 10 else 100
        self.assertEqual(self.turn([write] + reads, count=count, history=history), ('Done.', 'stop'))
        self.assertEqual(len(self.sent), 106)
        self.assertEqual(self.sent[-1]['messages'][1]['content'], 'Test')
        self.assertEqual(self.sent[-1]['messages'][-1]['tool_call_id'], 'call_105_0')
        self.assertIn('Reassess', self.sent[-1]['messages'][0]['content'])
        self.assertNotIn('Older request', json.dumps(self.sent[-1]))
        for body in self.sent:
            self.assertTrue(body['tools'])
            calls = [c['id'] for m in body['messages'] for c in m.get('tool_calls', [])]
            self.assertEqual(calls, [m['tool_call_id'] for m in body['messages'] if m['role'] == 'tool'])
        digest = json.loads(next(m['content'] for m in self.sent[-1]['messages'] if m['role'] == 'tool'))
        self.assertEqual(digest['confirmed_writes_this_turn'], {'update_scratchpad': 1})
        self.assertGreater(digest['condensed_results'], 90)
        self.assertTrue(digest['earlier_excerpts'])
        self.assertNotIn('Keep this task', self.sent[-1]['messages'][0]['content'])
        self.assertNotIn('earlier_excerpts', self.sent[-1]['messages'][0]['content'])
        self.assertIn('tool-usage', digest['current_result'])

    def test_single_oversized_result_has_explicit_truncation_and_valid_pair(self):
        def count(messages):
            return 65536 if any(m['role'] == 'tool' and len(m['content']) > 1600 for m in messages) else 100
        self.turn([[('read_skill', dict(name='chromium-browser'))]], count=count)
        row = self.sent[-1]['messages'][-1]
        self.assertEqual(row['tool_call_id'], 'call_1_0')
        self.assertTrue(json.loads(json.loads(row['content'])['current_result'])['truncated'])

    def test_unicode_result_with_escapes_compacts_without_reencoding_loop(self):
        def count(messages):
            return 65536 if any(m['role'] == 'tool' and len(m['content']) > 1800 for m in messages) else 100
        echo = EchoTool()
        with patch.object(echo, 'call', return_value='Synthetic marker ' + ('🍎茶\0' * 4000)):
            self.turn([[(echo.name, dict(value='test'))]], extra=(echo,), count=count)
        self.assertEqual(len(self.sent), 2)
        messages = self.sent[-1]['messages']
        self.assertNotIn('Synthetic marker', messages[0]['content'])
        self.assertIn('Synthetic marker', messages[-1]['content'])
        self.assertTrue(json.loads(json.loads(messages[-1]['content'])['current_result'])['truncated'])

    def test_compaction_preserves_batched_tool_ids_and_results(self):
        def count(messages):
            return 65536 if len(messages) > 5 else 100
        echo = EchoTool()
        steps = [[(echo.name, dict(value=f'{r}-{n}')) for n in range(2)] for r in range(4)]
        self.turn(steps, extra=(echo,), count=count)
        for i, body in enumerate(self.sent[1:], 1):
            system, objective, request, first, second = body['messages']
            ids = [call['id'] for call in request['tool_calls']]
            self.assertEqual(ids, [f'call_{i}_0', f'call_{i}_1'])
            self.assertEqual([first['tool_call_id'], second['tool_call_id']], ids)
            self.assertIn(f'tool result: {i-1}-0', first['content'])
            self.assertIn(f'tool result: {i-1}-1', second['content'])
            self.assertNotIn('tool result:', system['content'])
            if i > 1:
                self.assertIn(f'tool result: {i-2}-1', first['content'])

    def test_cancel_after_thousand_requests_prevents_next_dispatch(self):
        edits = [[('update_scratchpad', dict(pad='focus', content=str(i)))] for i in range(1001)]
        def count(messages):
            return 65536 if len(messages) > 6 else 100
        with self.assertRaises(RuntimeError):
            self.turn(edits, cancel=1001, count=count)
        self.assertEqual(self.pads.contents['focus'], '999')
        self.assertEqual(len(self.sent), 1001)

    def test_skip_repeated_write_but_allow_new_value_and_restore(self):
        first = ('update_scratchpad', dict(pad='focus', content='First'))
        other = ('update_scratchpad', dict(pad='focus', content='Second'))
        with patch.object(self.pads, 'update', wraps=self.pads.update) as update:
            self.turn([[first], [first], [other], [first]])
            self.assertEqual(update.call_count, 3)
            self.assertEqual(self.pads.contents['focus'], 'First')

    def test_scratchpad_churn_prompts_reassessment_without_blocking_edits(self):
        def edit(number):
            return [('update_scratchpad', dict(pad='focus', content=str(number)))]
        self.turn([edit(1), [('read_scratchpads', {})], edit(2), edit(3),
                   [('read_skill', dict(name='tool-usage'))], edit(4)], extra=(ReadScratchpads(self.pads),))
        def report(i):
            return json.loads(self.sent[i]['messages'][-1]['content'])['reporting']
        self.assertNotIn('original question', report(1))
        self.assertIn('2 scratchpad updates', report(3))
        self.assertIn('3 scratchpad updates', report(4))
        progress = json.loads(self.sent[4]['messages'][-1]['content'])['task_progress']
        self.assertEqual(progress['working_note_updates'], 3)
        self.assertNotIn('original question', report(6))
        self.assertEqual(self.pads.contents['focus'], '4')

    def test_successive_pad_snapshots_replace_only_obsolete_pad_batches(self):
        def edit(pad, content):
            return ('update_scratchpad', dict(pad=pad, content=content))
        self.turn([[('read_skill', dict(name='tool-usage'))],
                   [edit('focus', 'Plan A'), edit('intentions', 'Keep this intention')],
                   [edit('focus', 'Plan B')], [edit('focus', 'Plan C')]])
        wire = self.sent[-1]['messages']
        ids = [m['tool_call_id'] for m in wire if m['role'] == 'tool']
        self.assertEqual(ids, ['call_1_0', 'call_4_0'])
        self.assertEqual(ids, [c['id'] for m in wire for c in m.get('tool_calls', [])])
        latest = json.loads(wire[-1]['content'])
        self.assertEqual(latest['pads']['focus']['content'], 'Plan C')
        self.assertEqual(latest['pads']['intentions']['content'], 'Keep this intention')
        self.assertEqual(latest['task_progress']['working_note_updates'], 4)

    def test_buffered_answer_never_streams_reasoning_prefix(self):
        self.assertEqual(self.turn([], answer='Private</think> Final'), ('Final', 'stop'))
        self.assertEqual(self.answers, [('answer', 'Final')])
        for unsafe in ('A literal `</think>`.', '<think>unfinished', 'Private</think>', '<tool_call>leftover</tool_call>'):
            with self.assertRaises(RuntimeError):
                self.turn([], answer=unsafe)
        self.assertEqual(self.answers, [('answer', 'Final')])
