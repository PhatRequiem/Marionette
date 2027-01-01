"""Exercise the native tool loop with temporary profiles and synthetic responses."""
import json
import unittest
from unittest.mock import patch

import tests.checkout
from marionette.memory.scratchpads import ReadScratchpads, Scratchpads, UpdateScratchpad
from tests.fixtures.model import EchoTool
from tests.fixtures.tool_loop import ToolLoop


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.loop = ToolLoop(self)

    def run_owner_edits(self, steps, *, count=None):
        personal = Scratchpads()
        tool = UpdateScratchpad(self.loop.pads, personal, owner=True)
        with patch('tests.fixtures.tool_loop.UpdateScratchpad', return_value=tool):
            self.loop.turn(steps, owner=True, count=count)
        return personal

    def test_guest_failed_reads_preserve_legitimate_current_sender_actions(self):
        missing = ('read_skill', {'name': 'private-procedure'})
        edit = ('update_scratchpad', dict(pad='focus', content='Own task'))
        self.loop.turn([[missing]] * 4 + [[missing, edit]])
        self.assertEqual(self.loop.pads.contents['focus'], 'Own task')
        for body in self.loop.sent:
            self.assertNotIn('manage_skill', {t['function']['name'] for t in body['tools']})
        self.assertIn('Reassess', self.loop.sent[4]['messages'][0]['content'])

    def test_owner_can_learn_after_misses(self):
        searches = [[('list_skills', dict(query=f'missing-{n}'))] for n in range(5)]
        create = dict(action='create', name='route-review', description='Inspect routes', content='Check lengths.')
        self.loop.turn(searches + [[('manage_skill', create)]], owner=True)
        self.assertEqual(self.loop.library.read('route-review', owner=True)['content'], create['content'])

    def test_unlimited_requests_with_compaction_and_repeated_observations(self):
        reads = [[('read_skill', dict(name='tool-usage'))]] * 104
        write = [('update_scratchpad', dict(pad='focus', content='Keep this task'))]
        history = [dict(role='user', content='Older request'), dict(role='assistant', content='Earlier answer')]
        def count(messages):
            return 65536 if len(messages) > 10 else 100
        self.assertEqual(self.loop.turn([write] + reads, count=count, history=history), ('Done.', 'stop'))
        self.assertEqual(len(self.loop.sent), 106)
        self.assertEqual(self.loop.sent[-1]['messages'][1]['content'], 'Test')
        self.assertEqual(self.loop.sent[-1]['messages'][-1]['tool_call_id'], 'call_105_0')
        self.assertIn('Reassess', self.loop.sent[-1]['messages'][0]['content'])
        self.assertNotIn('Older request', json.dumps(self.loop.sent[-1]))
        for body in self.loop.sent:
            self.assertTrue(body['tools'])
            calls = [c['id'] for m in body['messages'] for c in m.get('tool_calls', [])]
            self.assertEqual(calls, [m['tool_call_id'] for m in body['messages'] if m['role'] == 'tool'])
        digest = json.loads(next(m['content'] for m in self.loop.sent[-1]['messages'] if m['role'] == 'tool'))
        self.assertEqual(digest['confirmed_writes_this_turn'], {'update_scratchpad': 1})
        self.assertGreater(digest['condensed_results'], 90)
        self.assertTrue(digest['earlier_excerpts'])
        self.assertNotIn('Keep this task', self.loop.sent[-1]['messages'][0]['content'])
        self.assertNotIn('earlier_excerpts', self.loop.sent[-1]['messages'][0]['content'])
        self.assertIn('tool-usage', digest['current_result'])

    def test_single_oversized_result_has_explicit_truncation_and_valid_pair(self):
        def count(messages):
            return 65536 if any(m['role'] == 'tool' and len(m['content']) > 1600 for m in messages) else 100
        self.loop.turn([[('read_skill', dict(name='chromium-browser'))]], count=count)
        row = self.loop.sent[-1]['messages'][-1]
        self.assertEqual(row['tool_call_id'], 'call_1_0')
        self.assertTrue(json.loads(json.loads(row['content'])['current_result'])['truncated'])

    def test_unicode_result_with_escapes_compacts_without_reencoding_loop(self):
        def count(messages):
            return 65536 if any(m['role'] == 'tool' and len(m['content']) > 1800 for m in messages) else 100
        echo = EchoTool()
        with patch.object(echo, 'call', return_value='Synthetic marker ' + ('🍎茶\0' * 4000)):
            self.loop.turn([[(echo.name, dict(value='test'))]], extra=(echo,), count=count)
        self.assertEqual(len(self.loop.sent), 2)
        messages = self.loop.sent[-1]['messages']
        self.assertNotIn('Synthetic marker', messages[0]['content'])
        self.assertIn('Synthetic marker', messages[-1]['content'])
        self.assertTrue(json.loads(json.loads(messages[-1]['content'])['current_result'])['truncated'])

    def test_compaction_preserves_batched_tool_ids_and_results(self):
        def count(messages):
            return 65536 if len(messages) > 5 else 100
        echo = EchoTool()
        steps = [[(echo.name, dict(value=f'{r}-{n}')) for n in range(2)] for r in range(4)]
        self.loop.turn(steps, extra=(echo,), count=count)
        for i, body in enumerate(self.loop.sent[1:], 1):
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
            self.loop.turn(edits, cancel=1001, count=count)
        self.assertEqual(self.loop.pads.contents['focus'], '999')
        self.assertEqual(len(self.loop.sent), 1001)

    def test_skip_repeated_write_but_allow_new_value_and_restore(self):
        first = ('update_scratchpad', dict(pad='focus', content='First'))
        other = ('update_scratchpad', dict(pad='focus', content='Second'))
        with patch.object(self.loop.pads, 'update', wraps=self.loop.pads.update) as update:
            self.loop.turn([[first], [first], [other], [first]])
            self.assertEqual(update.call_count, 3)
            self.assertEqual(self.loop.pads.contents['focus'], 'First')

    def test_repeated_pad_write_is_checked_per_scope_and_section(self):
        def edit(**fields):
            return ('update_scratchpad', {'pad': 'focus', 'content': 'Same', **fields})
        personal = self.run_owner_edits([[
            edit(), edit(scope='personal'), edit(scope='contact'),
            edit(scope='personal', pad='intentions'), edit(scope='personal', content='New'),
            edit(), edit(scope='personal', content='New')]])
        results = [json.loads(m['content']) for m in self.loop.sent[-1]['messages'] if m['role'] == 'tool']
        self.assertEqual([r['write_outcome'] for r in results],
                         ['changed', 'changed', 'rejected', 'changed', 'changed', 'rejected', 'rejected'])
        self.assertEqual(self.loop.pads.contents['focus'], 'Same')
        self.assertEqual(personal.contents['focus'], 'New')
        self.assertEqual(personal.contents['intentions'], 'Same')

    def test_scratchpad_churn_prompts_reassessment_without_blocking_edits(self):
        def edit(number):
            return [('update_scratchpad', dict(pad='focus', content=str(number)))]
        self.loop.turn([edit(1), [('read_scratchpads', {})], edit(2), edit(3),
                   [('read_skill', dict(name='tool-usage'))], edit(4)], extra=(ReadScratchpads(self.loop.pads),))
        def report(i):
            return json.loads(self.loop.sent[i]['messages'][-1]['content'])['reporting']
        self.assertNotIn('original question', report(1))
        self.assertIn('2 scratchpad updates', report(3))
        self.assertIn('3 scratchpad updates', report(4))
        progress = json.loads(self.loop.sent[4]['messages'][-1]['content'])['task_progress']
        self.assertEqual(progress['working_note_updates'], 3)
        self.assertNotIn('original question', report(6))
        self.assertEqual(self.loop.pads.contents['focus'], '4')

    def test_successive_pad_snapshots_replace_only_obsolete_pad_batches(self):
        def edit(pad, content):
            return ('update_scratchpad', dict(pad=pad, content=content))
        self.loop.turn([[('read_skill', dict(name='tool-usage'))],
                   [edit('focus', 'Plan A'), edit('intentions', 'Keep this intention')],
                   [edit('focus', 'Plan B')], [edit('focus', 'Plan C')]])
        wire = self.loop.sent[-1]['messages']
        ids = [m['tool_call_id'] for m in wire if m['role'] == 'tool']
        self.assertEqual(ids, ['call_1_0', 'call_4_0'])
        self.assertEqual(ids, [c['id'] for m in wire for c in m.get('tool_calls', [])])
        latest = json.loads(wire[-1]['content'])
        self.assertEqual(latest['pads']['focus']['content'], 'Plan C')
        self.assertEqual(latest['pads']['intentions']['content'], 'Keep this intention')
        self.assertEqual(latest['task_progress']['working_note_updates'], 4)

    def test_snapshot_replacement_keeps_other_scope_and_mixed_batches(self):
        def edit(scope, content, pad='focus'):
            return ('update_scratchpad', dict(scope=scope, pad=pad, content=content))
        self.run_owner_edits([[edit('contact', 'First task')],
                              [edit('personal', 'Independent project')],
                              [edit('personal', 'Sketch', 'intentions')],
                              [edit('personal', 'Draw'), edit('contact', 'Second task')],
                              [edit('contact', 'Ask', 'intentions')],
                              [edit('contact', 'Third task')]])
        wire = self.loop.sent[-1]['messages']
        ids = [m['tool_call_id'] for m in wire if m['role'] == 'tool']
        self.assertEqual(ids, ['call_1_0', 'call_3_0', 'call_4_0', 'call_4_1', 'call_6_0'])
        self.assertEqual(ids, [c['id'] for m in wire for c in m.get('tool_calls', [])])
        results = [json.loads(m['content']) for m in wire if m['role'] == 'tool']
        self.assertEqual([r['scope'] for r in results], ['contact', 'personal', 'personal', 'contact', 'contact'])
        self.assertEqual(results[1]['pads']['focus']['content'], 'Independent project')
        self.assertEqual(results[-1]['pads']['intentions']['content'], 'Ask')

    def test_tight_budget_preserves_scope_when_shortening_and_condensing(self):
        def count(messages):
            oversized = any(m['role'] == 'tool' and '<' * 1000 in m['content'] for m in messages)
            return 65536 if len(messages) > 4 or oversized else 100
        self.run_owner_edits([[('update_scratchpad', dict(scope='personal', pad='focus', content='<' * 1400))],
                              [('update_scratchpad', dict(pad='focus', content='Current task'))]], count=count)
        first, second = [json.loads(request['messages'][-1]['content']) for request in self.loop.sent[1:]]
        shortened = json.loads(first['current_result'])
        self.assertTrue(shortened['truncated'])
        self.assertEqual(shortened['scope'], 'personal')
        self.assertEqual(second['earlier_excerpts'][0]['scope'], 'personal')
        self.assertEqual(json.loads(second['current_result'])['scope'], 'contact')

    def test_buffered_answer_never_streams_reasoning_prefix(self):
        self.assertEqual(self.loop.turn([], answer='Private</think> Final'), ('Final', 'stop'))
        self.assertEqual(self.loop.answers, [('answer', 'Final')])
        for unsafe in ('A literal `</think>`.', '<think>unfinished', 'Private</think>', '<tool_call>leftover</tool_call>'):
            with self.assertRaises(RuntimeError):
                self.loop.turn([], answer=unsafe)
        self.assertEqual(self.loop.answers, [('answer', 'Final')])
