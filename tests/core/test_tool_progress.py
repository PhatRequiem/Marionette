"""Exercise the native tool loop with temporary profiles and synthetic responses."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx
from openai import OpenAI

from test_coordination import API, response
from contact_notes import ContactNotes, UpdateContactNotes
from scratchpads import Scratchpads, UpdateScratchpad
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

    def turn(self, steps, *, owner=False, answer='Done.', extra=()):
        tools = [ListSkills(self.library, owner, 'test'), ReadSkill(self.library, owner, 'test'),
                 UpdateScratchpad(self.pads), *extra]
        if owner:
            tools.append(ManageSkill(self.library, owner, 'test'))
        api = API('http://localhost', tools=tools)
        api.count = MagicMock(return_value=20)
        steps = iter(steps)

        def handle(request):
            self.sent.append(json.loads(request.content))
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
            return api.reply([dict(role='user', content='Test')], 1024,
                             on_delta=lambda kind, text: self.answers.append((kind, text)))

    def test_guest_miss_blocks_batched_and_later_writes_then_closes(self):
        missing = ('read_skill', {'name': 'private-procedure'})
        edit = ('update_scratchpad', dict(pad='focus', content='Unexpected'))
        self.assertEqual(self.turn([[missing, edit], [edit]]), ('Done.', 'stop'))
        self.assertEqual(self.pads.contents['focus'], '')
        self.assertEqual({t['function']['name'] for t in self.sent[1]['tools']},
                         {'read_skill', 'list_skills'})
        self.assertEqual(self.sent[-1]['tools'], [])
        self.assertIn('final answer', self.sent[-1]['messages'][-1]['content'])
        self.assertIn('Access is limited', self.sent[-1]['messages'][-1]['content'])
        self.turn([[edit]])
        self.assertEqual(self.pads.contents['focus'], 'Unexpected')

    def test_changed_queries_with_no_results_close_but_owner_can_learn_after_one(self):
        searches = [[('list_skills', dict(query=f'missing-{n}'))] for n in range(3)]
        self.turn(searches)
        self.assertEqual(self.sent[-1]['tools'], [])
        create = dict(action='create', name='route-review', description='Inspect routes', content='Check lengths.')
        self.turn([searches[0], [('manage_skill', create)]], owner=True)
        self.assertEqual(self.library.read('route-review', owner=True)['content'], create['content'])

    def test_stalled_guest_unexecuted_call_yields_access_notice(self):
        missing = ('read_skill', {'name': 'private-procedure'})
        answer, finish = self.turn([[missing]] * 3, answer='<tool_call>not executed</tool_call>')
        self.assertEqual(finish, 'stop')
        self.assertIn('Access limited', answer)
        self.assertEqual(self.answers, [('answer', answer)])

    def test_stalled_guest_echoed_instruction_yields_access_notice(self):
        from inference import ACCESS_INSTRUCTION, ACCESS_NOTICE
        missing = ('read_skill', {'name': 'unavailable'})
        result = self.turn([[missing]] * 3, answer=ACCESS_INSTRUCTION + '\nFinal answer: unavailable')
        self.assertEqual(result, (ACCESS_NOTICE, 'stop'))
        self.assertEqual(self.answers, [('answer', ACCESS_NOTICE)])

    def test_unsupported_note_blocks_more_notes_but_leaves_other_tools(self):
        store = ContactNotes(self.library.root.parent / 'notes')
        identity = dict(contact_uuid='00000000-0000-4000-8000-000000000001', display_name='Synthetic')
        notes = UpdateContactNotes(store, identity, store.current(identity), message='How many were sick?')
        note = ('update_contact_notes', dict(action='add', content='Prefers health topics.'))
        with patch.object(notes, 'call', wraps=notes.call) as call:
            self.turn([[note, note]], extra=(notes,))
            self.assertEqual(call.call_count, 1)
        remaining = {t['function']['name'] for t in self.sent[1]['tools']}
        self.assertNotIn('update_contact_notes', remaining)
        self.assertIn('update_scratchpad', remaining)
        self.assertEqual(store.current(identity), '# Synthetic\n')

    def test_repeated_subsets_are_not_new_discoveries(self):
        self.turn([[('list_skills', dict(query=q))] for q in ('', 'search', 'planning', 'skills')])
        self.assertEqual(self.sent[-1]['tools'], [])

    def test_fresh_reads_do_not_count_as_stalls_but_repeated_results_do(self):
        reads = [[('read_skill', dict(name=name))] for name in sorted(self.library.base)[:5]]
        self.turn(reads + [reads[-1]] * 3)
        self.assertTrue(self.sent[5]['tools'])
        self.assertEqual(self.sent[-1]['tools'], [])

    def test_skip_repeated_write_but_allow_new_value_and_restore(self):
        first = ('update_scratchpad', dict(pad='focus', content='First'))
        other = ('update_scratchpad', dict(pad='focus', content='Second'))
        with patch.object(self.pads, 'update', wraps=self.pads.update) as update:
            self.turn([[first], [first], [other], [first]])
            self.assertEqual(update.call_count, 3)
            self.assertEqual(self.pads.contents['focus'], 'First')

    def test_rewording_the_same_pad_cannot_keep_a_turn_alive(self):
        writes = [[('update_scratchpad', dict(pad='focus', content=str(i)))] for i in range(4)]
        self.turn(writes)
        self.assertEqual(self.sent[-1]['tools'], [])
        self.turn(writes[:2] + [[('read_skill', {'name': 'tool-usage'})]] + writes[2:])
        self.assertTrue(self.sent[-1]['tools'])

    def test_reserve_final_request_and_reject_late_tool_dispatch(self):
        read = ('read_skill', dict(name='tool-usage'))
        with patch('inference.MAX_LLM_CALL_PER_RUN', 2):
            self.turn([[read]])
            self.assertEqual(self.sent[-1]['tools'], [])
            with self.assertRaisesRegex(RuntimeError, 'not enabled'):
                self.turn([[read], [('update_scratchpad', dict(pad='focus', content='Unexpected'))]])
            self.assertEqual(self.pads.contents['focus'], '')

    def test_buffered_answer_never_streams_reasoning_prefix(self):
        self.assertEqual(self.turn([], answer='Private</think> Final'), ('Final', 'stop'))
        self.assertEqual(self.answers, [('answer', 'Final')])
        for unsafe in ('A literal `</think>`.', '<think>unfinished', 'Private</think>', '<tool_call>leftover</tool_call>'):
            with self.assertRaises(RuntimeError):
                self.turn([], answer=unsafe)
        self.assertEqual(self.answers, [('answer', 'Final')])
