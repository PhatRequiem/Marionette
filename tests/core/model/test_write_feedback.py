"""Write confirmations use actual tool results and remain scoped to one call."""
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

import tests.checkout
from marionette.memory.contact_notes import ContactNotes, UpdateContactNotes
from marionette.memory.scratchpads import Scratchpads, UpdateScratchpad
from marionette.memory.soul import Soul, UpdateSoul
from marionette.model.coordination import Coordinator
from marionette.model.tool_results import tool_outcome, write_feedback


class WriteFeedbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def call(self, tool, **args):
        model = {'model': 'synthetic', 'model_server': 'http://localhost:1234/v1'}
        agent = Coordinator(model, [tool], Event())
        with patch('marionette.logs.diagnostics.log'):
            return json.loads(agent._call_tool(tool.name, json.dumps(args)))

    def test_write_feedback_identifies_affected_store(self):
        for tool, target in [('update_contact_notes', 'sender’s notes'), ('update_scratchpad', 'sender’s saved scratchpad'),
                             ('update_soul', 'Shared identity'), ('manage_skill', 'Private procedure')]:
            feedback = json.loads(write_feedback(tool, dict(success=True, changed=True)))
            self.assertIn(target, feedback['reporting'])

    def test_personal_scratchpad_feedback_identifies_shared_state(self):
        tool = UpdateScratchpad(Scratchpads(), Scratchpads(), owner=True)
        result = self.call(tool, scope='personal', pad='focus', content='Sketch a scene.')
        self.assertEqual(result['write_outcome'], 'changed')
        self.assertIn('personal scratchpad', result['reporting'])
        self.assertIn('shared across contacts', result['reporting'])
        self.assertNotIn('sender', result['reporting'])

    def test_duplicate_add_is_rejected_with_existing_entry(self):
        store = ContactNotes(self.root / 'notes')
        identity = dict(contact_uuid='00000000-0000-4000-8000-000000000001', display_name='Synthetic')
        tool = UpdateContactNotes(store, identity, store.current(identity), message='I prefer metric.')
        note = dict(action='add', content='Prefers metric.')
        first = self.call(tool, **note)
        second = self.call(tool, **note)
        self.assertEqual(first['write_outcome'], 'changed')
        self.assertEqual(second['write_outcome'], 'rejected')
        self.assertFalse(second['success'])
        self.assertTrue(second['already_present'])
        self.assertIn('No new save', second['reporting'])
        self.assertEqual(first['content'], second['content'])

    def test_soul_and_pad_changes_and_noops(self):
        store = Soul(self.root / 'soul/profile.json')
        soul = UpdateSoul(store, store.read()['revisions'][-1])
        pad = UpdateScratchpad(Scratchpads())
        for tool, args in [(soul, dict(name='Test')), (pad, dict(pad='focus', content='Draft'))]:
            first = self.call(tool, **args)
            second = self.call(tool, **args)
            self.assertEqual(first['write_outcome'], 'changed')
            self.assertTrue(second['success'])
            self.assertEqual(second['write_outcome'], 'unchanged')
            self.assertEqual(tool_outcome(tool.name, second), 'Unchanged')
        self.assertEqual(len(store.read()['revisions']), 2)
        failure = self.call(pad, pad='focus', content='x' * 1501)
        self.assertEqual(failure['write_outcome'], 'rejected')
        self.assertEqual(failure['pads']['focus']['content'], 'Draft')

    def test_skill_noop_and_missing_confirmation(self):
        result = json.loads(write_feedback('manage_skill', dict(success=True, changed=False, revision=3)))
        self.assertEqual(result['write_outcome'], 'unchanged')
        self.assertEqual(result['revision'], 3)
        for value in ('broken', {}, dict(success=True), dict(success='true', changed=True)):
            result = json.loads(write_feedback('manage_skill', value))
            self.assertEqual(result['write_outcome'], 'unverified')
