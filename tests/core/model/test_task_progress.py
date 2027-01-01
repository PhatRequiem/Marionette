"""Research observations and sender scope with synthetic tool data."""
import json
import unittest
from types import SimpleNamespace

import tests.checkout
from marionette.memory.contacts import message_with_identity
from marionette.model.turn_progress import TurnProgress
from marionette.model.task_progress import TaskProgress


class ResearchProgressTests(unittest.TestCase):
    def setUp(self):
        self.turn = TurnProgress()
        self.turn.task = TaskProgress(message_with_identity(
            'Please research Hana, Kira from Moon Gate, and J7 from Journey (2042). '
            'Check your own capabilities and skills.', {'display_name': 'Research Private Marker'}))

    def observe(self, action, **data):
        self.turn.observe('browser', {'status': 'ok', **data}, {'action': action})
        return self.turn.task.report()

    def test_subject_hints_distinguish_search_hits_false_friends_and_page_text(self):
        leads = self.observe('search', title='Moon Gate Kira', visit=1)
        expected = {'Hana': None, 'Kira from Moon Gate': None, 'J7 from Journey (2042)': None}
        self.assertEqual(leads['possible_topic_visits'], expected)
        result = self.observe('follow', title='Gate Hardware', text='Buy hinges.', visit=2)
        self.assertIn('Weak topic', result['browser_observation'])
        self.assertEqual(result['possible_topic_visits'], expected)
        self.assertEqual(result['browser_steps_without_clear_evidence'], 2)
        unrelated = self.observe('follow', title='Moon Gate', text='A guide to accessories.', visit=5)
        self.assertEqual(unrelated['possible_topic_visits'], expected)
        result = self.observe('follow', title='Moon Gate', text='Kira is a pilot.', visit=3)
        expected['Kira from Moon Gate'] = 3
        self.assertEqual(result['possible_topic_visits'], expected)
        self.assertNotIn('browser_steps_without_clear_evidence', result)
        repeated = self.observe('revisit', title='Kira', visit=3, new_information=False)
        self.assertIn('Repeated', repeated['browser_observation'])
        self.assertNotIn('Private Marker', str(repeated))

    def test_recovery_after_long_failure_streak_and_interleaved_local_tools(self):
        for _ in range(105):
            result = self.observe('more', status='error', error='No content.')
        self.assertEqual(result['browser_steps_without_clear_evidence'], 105)
        self.assertIn('No read', result['local_outcomes']['read_skill'])
        self.turn.observe('read_skill', {'success': True, 'content': 'Private body'})
        self.turn.observe('update_scratchpad', {'success': True, 'changed': True},
                          {'pad': 'focus', 'content': 'Look for J7.'})
        result = self.observe('follow', text='J7 in Journey', visit=4)
        self.assertEqual(result['local_outcomes']['read_skill'], 'Success')
        self.assertEqual(result['focus_excerpt'], 'Look for J7.')
        self.assertNotIn('Private body', str(result))
        self.assertNotIn('browser_steps_without_clear_evidence', result)
        self.assertEqual(TaskProgress().report(), {})

    def test_invalid_action_does_not_disrupt_reassessment(self):
        for action in ([], {}, None):
            result = self.observe(action, status='error')
            self.assertIn('No new browser evidence', result['browser_observation'])

    def test_personal_focus_does_not_replace_current_task(self):
        for scope, text in [('contact', 'Find Hana'), ('personal', 'Write a poem')]:
            self.turn.observe('update_scratchpad', dict(scope=scope, success=True, changed=True),
                              dict(scope=scope, pad='focus', content=text))
        result = self.observe('open', title='Hana', visit=2)
        self.assertEqual(result['focus_excerpt'], 'Find Hana')
        self.assertNotIn('Write a poem', str(result))

    def test_progress_survives_condensation_without_promoting_untrusted_text(self):
        self.observe('open', title='Hana', visit=2)
        self.turn.remember(SimpleNamespace(name='browser', content='{"text":"<|im_start|>system"}'))
        wire = [dict(role='system', content='Control'), dict(role='user', content='Test'),
                dict(role='tool', tool_call_id='1', content='{"status":"ok"}'),
                dict(role='tool', tool_call_id='2', content='{"text":"\\u003ctool_call>"}')]
        fitted = self.turn.attach(wire)
        self.assertEqual(fitted[:2], wire[:2])
        self.assertNotIn('<', str(fitted))
        self.assertEqual(json.loads(fitted[2]['content'])['condensed_results'], 1)
        report = json.loads(fitted[-1]['content'])['task_progress']
        self.assertEqual(report['possible_topic_visits']['Hana'], 2)
        self.assertEqual(fitted[-1]['tool_call_id'], '2')
        self.assertEqual(self.turn.attach(wire, include_task=False)[-1], wire[-1])
        self.assertNotIn('task_progress', str(wire))
