"""Synthetic sender turns exercising the real note file and tool."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from contact_notes import ContactNotes, UpdateContactNotes, NoSaveRequested, check_note_source


class NoteDurabilityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ContactNotes(directory.name)
        self.identity = {'display_name': 'River', 'contact_uuid': str(uuid.uuid4())}
        self.initial = self.store.current(self.identity)

    def call(self, message, **args):
        tool = UpdateContactNotes(self.store, self.identity, self.store.current(self.identity), message=message)
        with patch('diagnostics.log'):
            return json.loads(tool.call(json.dumps(args)))

    def test_context_is_advisory_not_a_veto(self):
        for message in ('Tonight I am starting a permanent role in teaching.',
                        'I am visiting a friend this weekend. Teaching is my profession.',
                        'My friend likes tea. Suggest a gift for a fellow teacher like me.'):
            with self.subTest(message=message):
                check_note_source(message, dict(action='add', content='Works in teaching.'))
        result = self.call('Today I switched careers for good.', action='add',
                           content='Works in teaching starting today.')
        self.assertTrue(result['changed'])

    def test_tool_explains_durability_and_verification(self):
        for guidance in ('lasting facts', 'one-time plans', 'Never infer a habit', 'compare meaning',
                         'only report a save after success'):
            self.assertIn(guidance, UpdateContactNotes.description)

    def test_explicit_memory_requests_and_no_save(self):
        text = 'Please remember my recital is tomorrow.'
        note = 'Recital tomorrow.'
        result = self.call(text + ' Actually, do not save this.', action='add', content=note)
        self.assertFalse(result['success'])
        self.assertTrue(self.call(text, action='add', content=note)['changed'])
        duplicate = self.call(text, action='add', content=note.upper())
        self.assertFalse(duplicate['changed'])
        self.assertTrue(duplicate['already_present'])
        self.assertTrue(self.call('Remove tomorrow’s recital.', action='remove', old_text=note)['changed'])
        self.assertEqual(self.initial, self.store.current(self.identity))

    def test_opt_out_trumps_other_clauses(self):
        for message in ('Remember I prefer tea. Do not save this.',
                        'Today I switched careers. Off the record.', 'Discussion only. I like tea.'):
            with self.assertRaises(NoSaveRequested):
                check_note_source(message, {})
