"""Synthetic sender turns exercising the real note file and tool."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from contact_notes import ContactNotes, UpdateContactNotes, UnsupportedNote, check_note_source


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

    def test_plans_and_one_off_choices_do_not_establish_preferences(self):
        for message in ('Going out for dinner.', 'I’m going to order tea.', 'I’ll have tea.',
                        'I prefer tea tonight.', 'For this answer only, use metric.',
                        'Having tea for the party.', 'I am visiting a friend this weekend.'):
            with self.subTest(message=message):
                with self.assertRaises(UnsupportedNote):
                    check_note_source(message, {})
                result = self.call(message, action='add', content='Prefers tea.')
                self.assertTrue(result['source_blocked'])
                self.assertFalse(result['changed'])
                self.assertEqual(self.initial, self.store.current(self.identity))

    def test_distinguish_one_off_choice_from_durable_fact(self):
        message = 'I generally prefer tea, but tonight I am having cocoa.'
        for candidate in ('Prefers cocoa.', 'Prefers tea. Drinking cocoa tonight.'):
            result = self.call(message, action='add', content=candidate)
            self.assertFalse(result['success'])
            self.assertFalse(result['source_blocked'])
        saved = self.call(message, action='add', content='Prefers tea.')
        self.assertTrue(saved['changed'])
        self.assertEqual(saved['current_entries'], ['Prefers tea.'])
        result = self.call('I’ll take cocoa.', action='patch', old_text='tea', content='cocoa')
        self.assertFalse(result['changed'])
        self.assertEqual(result['current_entries'], ['Prefers tea.'])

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

    def test_explicit_save_covers_its_own_clause(self):
        for text in ('Remember I prefer tea. I’m having cocoa tonight.',
                     'I prefer tea, tonight I am having cocoa.'):
            check_note_source(text, {})
            check_note_source(text, dict(action='add', content='Prefers tea.'))
            for proposal in ('Prefers cocoa.', 'Having cocoa tonight.'):
                with self.assertRaises(ValueError):
                    check_note_source(text, dict(action='add', content=proposal))
        for text in ('Sure!', 'Yes.', 'Cocoa for the new year.'):
            with self.assertRaises(UnsupportedNote):
                check_note_source(text, {})
