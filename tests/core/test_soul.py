"""Soul persistence and prompt integration using isolated synthetic state."""
from datetime import date
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contact_notes import ContactNotes, LIMIT
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul, UpdateSoul
from marionette.model.inference import API


class SoulTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'soul/profile.json'
        self.store = Soul(self.path)

    def test_starting_reference_restore_and_revision_provenance(self):
        state = self.store.read()
        self.assertEqual(state['revisions'][-1]['name'], '')
        self.assertEqual(state['revisions'][-1]['content'], '')
        self.store.save('Synthetic self description.', state['revisions'][-1], name='Test')
        reopened = Soul(self.path).read()
        self.assertEqual(reopened['uuid'], state['uuid'])
        self.assertEqual(reopened['revisions'][0], state['revisions'][0])
        self.assertEqual(reopened['revisions'][1]['source'], 'update_soul')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        backup = self.root / 'restored/identity.json'
        backup.parent.mkdir()
        shutil.copy2(self.path, backup)
        self.assertEqual(Soul(backup).read(), reopened)

    def test_limits_stale_edits_and_failed_write_preserve_identity(self):
        tool = UpdateSoul(self.store, self.store.read()['revisions'][-1])
        def call(**args): return json.loads(tool.call(json.dumps(args)))
        self.assertFalse(call(content='x'*(LIMIT+1))['success'])
        self.assertTrue(call(content='')['success'])
        self.assertFalse(call(name='x'*81)['success'])
        self.assertFalse(call(name='bad\nname')['success'])
        self.assertFalse(call()['success'])
        self.assertFalse(call(content='x', uuid='changed')['success'])
        self.assertTrue(call(content='é'*LIMIT)['success'])
        self.store.save('external change', self.store.read()['revisions'][-1], name='External')
        self.assertFalse(call(content='stale')['success'])
        self.assertEqual(tool.current['content'], 'external change')
        before = self.path.read_bytes()
        with patch('marionette.memory.soul.os.replace', side_effect=OSError('disk failure')):
            self.assertFalse(call(content='new')['success'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(list(self.path.parent.glob('.self-*')))

    def test_system_refresh_across_sources_clear_rollover_and_real_tool_loop(self):
        import httpx
        from openai import OpenAI
        from tests.fixtures.model import response
        profiles = ContactProfiles(self.root / 'contacts/profiles.json')
        owner = profiles.profiles[0]
        chars = ContactNotes(self.root / 'contact_notes')
        api = API('http://localhost')
        captured = []
        # Exercise the real API/Coordinator path; only HTTP and tokenization are synthetic.
        def handle(request):
            body = json.loads(request.content)
            captured.append(body)
            if len(captured) == 1:
                return response({'tool_calls': [{'index': 0, 'id': 'self_edit', 'type': 'function',
                    'function': {'name': 'update_soul',
                    'arguments': json.dumps({'content': 'Synthetic evolving self.', 'name': 'Test'})}}]}, 'tool_calls')
            return response({'content': 'Done.'}, 'stop')
        def make_sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(handle)))
        counted = []
        def count(messages):
            full = api.body(messages)['messages']
            counted.append(full)
            return len(full)*10
        api.count = count
        convo = Conversation(api, 256, profiles, owner, chars, soul=self.store)
        with (patch('marionette.model.inference.OpenAI', side_effect=make_sdk), patch('marionette.logs.diagnostics.log'),
              patch('marionette.model.inference.date') as clock):
            clock.today.return_value = date(2026, 12, 30)
            convo.turn('Your name is Test. You are my synthetic assistant.')
            convo.finish_preparation()
            guidance = 'Today is Wednesday, 12/30/2026.\n\n' + api.feature_prompt('identity.md')
            self.assertIn('skip the contact tool', guidance)
            self.assertEqual(captured[0]['messages'][0], {'role': 'system', 'content': guidance})
            self.assertEqual(captured[1]['messages'][0], captured[0]['messages'][0])
            descriptions = {t['function']['name']: t['function']['description'] for t in captured[0]['tools']}
            self.assertIn('even if your soul is blank', descriptions['update_soul'])
            self.assertIn('Exclude what the sender calls you', descriptions['update_contact_notes'])
            self.assertTrue(json.loads(captured[1]['messages'][-1]['content'])['success'])
            convo.turn('visitor', source='discord', sender_id='123')
            convo.finish_preparation()
            self.assertEqual(captured[-1]['messages'][0]['content'], guidance + '\n\nName: Test\n\nSynthetic evolving self.')
            self.assertNotIn('update_soul', {t['function']['name'] for t in captured[-1]['tools']})
            self.assertIn('update_soul', {t['function']['name'] for t in captured[0]['tools']})
            convo.turn('/clear', source='discord', sender_id='123')
            convo.history = [{'role': role, 'content': 'old'} for _ in range(10)
                             for role in ('user', 'assistant')]
            convo.turn('after rollover', source='discord', sender_id='123')
            convo.finish_preparation()
        self.assertEqual(sum(m['role']=='system' for m in captured[-1]['messages']), 1)
        self.assertEqual(counted[-1][0]['content'].count(guidance), 1)
        self.assertIn('Synthetic evolving self.', counted[-1][0]['content'])
        self.assertLess(len(convo.history), 20)
        self.assertEqual(chars.current(profiles.resolve('terminal', owner['uuid'])), '# Phat\n')
        self.assertTrue(all(m['role'] != 'system' for m in convo.history))

    def test_invalid_state_is_not_reinitialized(self):
        self.path.write_text('{broken')
        with self.assertRaises(ValueError): Soul(self.path)
        self.assertEqual(self.path.read_text(), '{broken')

    def test_partial_updates_clearing_and_migration(self):
        state = self.store.read()
        legacy = {'schema_version': 1, 'uuid': state['uuid'], 'revisions': [
            {'content': 'Historical description.', 'source': 'original',
             'created_at': state['revisions'][0]['created_at']}]}
        self.path.write_text(json.dumps(legacy))
        migrated = Soul(self.path)
        state = migrated.read()
        self.assertEqual(state['uuid'], legacy['uuid'])
        self.assertEqual(state['schema_version'], 2)
        self.assertEqual(state['revisions'][0]['content'], 'Historical description.')
        api = API('http://localhost')
        tool = UpdateSoul(migrated, migrated.read()['revisions'][-1])
        result = json.loads(tool.call(json.dumps({'name': 'New name'})))
        self.assertTrue(result['success'])
        self.assertEqual(result['content'], 'Historical description.')
        result = json.loads(tool.call(json.dumps({'content': ''})))
        self.assertEqual(result['name'], 'New name')
        current = migrated.read()['revisions'][-1]
        self.assertEqual(current['name'], 'New name')
        self.assertEqual(migrated.prompt(current), 'Name: New name')
        result = json.loads(tool.call(json.dumps({'name': ''})))
        self.assertTrue(result['success'])
        api.system_prompt = migrated.prompt(migrated.read()['revisions'][-1])
        self.assertIsNone(api.system_prompt)
        with patch('marionette.model.inference.date') as clock:
            clock.today.return_value = date(2026, 12, 30)
            self.assertEqual(api.body([{'role': 'user', 'content': 'hi'}])['messages'],
                             [{'role': 'system', 'content': 'Today is Wednesday, 12/30/2026.'},
                              {'role': 'user', 'content': 'hi'}])
        self.assertEqual(migrated.read()['revisions'][0]['content'], 'Historical description.')
        self.assertEqual(Soul(self.path).read(), migrated.read())
