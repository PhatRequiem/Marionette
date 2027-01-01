"""Saved working-state limits and native tool-loop integration."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contacts import ContactProfiles
from marionette.memory.scratchpads import Scratchpads, UpdateScratchpad, LIMITS
from marionette.memory.soul import Soul
from marionette.model.inference import API
from marionette.persistence.database import Store
from marionette.skills.library import SkillLibrary
from tests.fixtures.model import response


class ScratchpadTests(unittest.TestCase):
    def test_unicode_boundaries_clear_and_rejection_preserve_other_pads(self):
        pads = Scratchpads()
        tool = UpdateScratchpad(pads)
        for name, limit in LIMITS.items():
            result = json.loads(tool.call(json.dumps({'pad': name, 'content': 'é' * limit})))
            self.assertTrue(result['success'])
            before = pads.read()
            result = json.loads(tool.call(json.dumps({'pad': name, 'content': 'é' * (limit + 1)})))
            self.assertFalse(result['success'])
            self.assertEqual(pads.read(), before)
        for args in ({'pad': '../soul', 'content': 'x'}, {'pad': 'focus', 'content': 2},
                     {'pad': 'focus', 'content': '\x00'}, {'pad': 'focus'},
                     {'pad': 'focus', 'content': 'x', 'extra': True}):
            before = pads.read()
            self.assertFalse(json.loads(tool.call(json.dumps(args)))['success'])
            self.assertEqual(pads.read(), before)
        self.assertTrue(json.loads(tool.call('{"pad":"focus","content":""}'))['success'])
        self.assertEqual(pads.contents['focus'], '')
        self.assertEqual(len(pads.contents['working_space']), 3000)
        self.assertEqual(Scratchpads().contents, dict.fromkeys(LIMITS, ''))
        pads.clear()
        self.assertEqual(pads.contents, dict.fromkeys(LIMITS, ''))

    def test_tools_follow_uuid_across_discord_switches_and_linked_terminal(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        profiles = ContactProfiles(Path(temp.name) / 'contacts/profiles.json')
        owner = profiles.profiles[0]
        owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        profiles.save()
        api = API('http://localhost')
        api.count = lambda messages: 20
        conversation = Conversation(api, 8192, profiles, owner)
        sent = []
        def handle(request):
            sent.append(json.loads(request.content))
            n = len(sent)
            if n in (1, 2):
                name = 'update_scratchpad' if n == 1 else 'read_scratchpads'
                args = '{"pad":"focus","content":"Synthetic task"}' if n == 1 else '{}'
                return response({'tool_calls': [{'index': 0, 'id': f'call_{n}', 'type': 'function',
                                 'function': {'name': name, 'arguments': args}}]}, 'tool_calls')
            return response({'content': 'Done.'}, 'stop')
        def sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(handle)))

        with patch('marionette.model.inference.OpenAI', side_effect=sdk), patch('marionette.logs.diagnostics.write'):
            conversation.turn('Set your focus')
            self.assertIn('Synthetic task', sent[2]['messages'][-1]['content'])
            conversation.turn('/clear')
            conversation.turn('Review', source='discord', sender_id='456')
            self.assertNotIn('Synthetic task', json.dumps(sent[-1]))
            read, write = api.tools
            self.assertNotIn('Synthetic task', read.call('{}'))
            self.assertFalse(json.loads(read.call('{"contact_uuid":"123"}'))['success'])
            self.assertTrue(json.loads(write.call('{"pad":"focus","content":"Visitor task"}'))['success'])
            conversation.turn('Review', source='discord', sender_id='123')
            self.assertIn('Synthetic task', sent[-1]['messages'][-1]['content'])
            self.assertNotIn('Visitor task', json.dumps(sent[-1]))
            self.assertNotIn('Synthetic task', json.dumps(conversation.history))
            self.assertIn('Synthetic task', api.tools[0].call('{}'))
            conversation.turn('Review again', source='discord', sender_id='456')
            self.assertIn('Visitor task', sent[-1]['messages'][-1]['content'])
            self.assertNotIn('Synthetic task', json.dumps(sent[-1]))
            conversation.turn('Review again')
            self.assertIn('Synthetic task', sent[-1]['messages'][-1]['content'])
            conversation.finish_preparation()
        self.assertEqual({t['function']['name'] for t in sent[0]['tools']},
                         {'read_scratchpads', 'update_scratchpad'})


class PersistentScratchpadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('marionette.logs.diagnostics.write'))
        profiles = ContactProfiles(self.root / 'contacts/profiles.json')
        profiles.profiles[0]['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        profiles.save()
        self.open_chat()

    def open_chat(self):
        profiles = ContactProfiles(self.root / 'contacts/profiles.json')
        soul = Soul(self.root / 'soul/profile.json')
        self.store = self.enterContext(closing(Store(self.root / 'conversations/marionette.sqlite3')))
        self.api = API('http://127.0.0.1:1')
        self.api.count = lambda messages: 40
        self.chat = Conversation(self.api, 65536, profiles, profiles.profiles[0],
                                 store=self.store, session_id=self.store.start(), soul=soul)
        self.chat.skills = SkillLibrary(self.root)

    def turn(self, *edits, **sender):
        results = []
        def reply(messages, reserve, *, on_delta):
            self.metadata = json.loads(messages[-1]['content'].split('\n', 1)[1].split('\n\nMessage:\n')[0])
            tools = {tool.name: tool for tool in self.api.turn_tools}
            for edit in edits:
                results.append(json.loads(tools['update_scratchpad'].call(edit)))
            return 'Done.', 'stop'
        with patch.object(self.api, 'reply', side_effect=reply):
            self.chat.turn('Continue.', **sender)
            self.chat.finish_preparation()
        for history in self.chat.histories.values():
            for message in history:
                self.assertNotIn('scratchpads"', message['content'])
        return results

    def test_both_scopes_and_linked_accounts_survive_reopening(self):
        personal = dict(scope='personal', pad='focus', content='Explore rhyme 🌷')
        contact = dict(pad='focus', content='Owner draft')
        guest = dict(source='discord', sender_id='456')
        saved = self.turn(personal, contact)
        self.assertTrue(all(item['changed'] for item in saved))
        self.assertNotIn('scratchpads', self.metadata)
        self.assertNotIn('personal_scratchpads', self.metadata)
        self.turn(dict(pad='focus', content='Guest draft'), **guest)
        self.assertNotIn('scratchpads', self.metadata)
        self.assertEqual(self.metadata['personal_scratchpads'], saved[0]['pads'])
        self.chat.turn('/clear')
        self.chat.turn('/resetskills')
        self.store.end(self.chat.session_id)
        self.store.close()

        self.open_chat()
        self.assertEqual(self.chat.histories, {})
        unchanged, = self.turn(personal, source='discord', sender_id='123')
        self.assertFalse(unchanged['changed'])
        self.assertEqual(self.metadata['scratchpads'], saved[1]['pads'])
        self.assertEqual(self.metadata['personal_scratchpads'], saved[0]['pads'])
        self.assertEqual(unchanged['pads'], saved[0]['pads'])
        stamp = datetime.fromisoformat(unchanged['pads']['focus']['updated_at'])
        self.assertEqual(stamp.tzinfo, timezone.utc)
        self.turn(**guest)
        self.assertEqual(self.metadata['scratchpads']['focus']['content'], 'Guest draft')
        self.assertNotIn('Owner draft', str(self.metadata))
        self.assertEqual(self.metadata['personal_scratchpads'], saved[0]['pads'])
        origins = self.store.db.execute(
            "SELECT p.owner_uuid, m.contact_uuid FROM scratchpads p JOIN messages m "
            "USING(session_id,message_id) WHERE m.kind='input' ORDER BY p.scope").fetchall()
        self.assertEqual(len(origins), 3)
        self.assertTrue(all(owner == contact_id for owner, contact_id in origins[:2]))
        self.assertEqual(origins[2][0], self.chat.soul.read()['uuid'])
        self.assertEqual(origins[2][1], self.chat.terminal_profile['uuid'])

    def test_clearing_and_failed_updates_are_atomic(self):
        entry = dict(scope='personal', pad='intentions', content='Compose a song')
        self.turn(entry, dict(entry, scope='contact'))
        self.store.db.execute("""CREATE TEMP TRIGGER reject_edit BEFORE UPDATE ON scratchpads
                                 BEGIN SELECT RAISE(ABORT, 'private failure detail'); END""")
        failed, = self.turn(dict(entry, content='New idea'))
        self.assertFalse(failed['success'])
        self.assertFalse(failed['changed'])
        self.assertNotIn('private failure detail', str(failed))
        self.assertEqual(failed['pads'], self.metadata['personal_scratchpads'])
        self.assertFalse(self.store.db.in_transaction)
        self.store.db.execute('DROP TRIGGER reject_edit')
        changed, cleared = self.turn(dict(entry, scope='contact', content='New plan'), dict(entry, content=''))
        self.assertTrue(changed['changed'] and cleared['changed'])
        self.assertIsNone(cleared['pads']['intentions']['updated_at'])
        self.store.close()
        self.open_chat()
        self.turn()
        self.assertNotIn('personal_scratchpads', self.metadata)
        self.assertEqual(self.metadata['scratchpads'], changed['pads'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM scratchpads').fetchone()[0], 1)

    def test_invalid_scope_and_contact_selectors_cannot_redirect_writes(self):
        edit = dict(pad='focus', content='Bad edit')
        rejected = self.turn(*(dict(edit, **extra) for extra in [
            dict(scope='someone'), dict(scope=None), dict(scope=['personal']),
            dict(scope='personal', contact_uuid='123'), dict(owner_uuid='456')]))
        self.assertTrue(all(not item['success'] for item in rejected))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM scratchpads').fetchone()[0], 0)

    def test_large_pads_cannot_lock_the_sender_out_after_restart(self):
        pad = dict(pad='working_space', content='🌷' * LIMITS['working_space'])
        self.turn(pad, dict(pad, scope='personal'))
        self.store.close()
        self.open_chat()
        self.api.count = lambda messages: 65536 if '🌷' in str(messages) else 100
        self.turn()
        self.assertEqual(self.metadata['scratchpads_omitted']['scopes'], ['contact', 'personal'])
        self.assertNotIn('🌷', str(self.metadata))
        reader = next(tool for tool in self.api.turn_tools if tool.name == 'read_scratchpads')
        for scope in ('contact', 'personal'):
            state = json.loads(reader.call({'scope': scope}))
            self.assertEqual(state['pads']['working_space']['content'], pad['content'])
        history = self.chat.history.copy()
        with self.assertRaisesRegex(ValueError, 'too large'):
            self.chat.turn('Huge input 🌷')
        self.assertEqual(self.chat.history, history)
        cleared, = self.turn(dict(pad, scope='personal', content=''))
        self.assertTrue(cleared['changed'])
        self.assertEqual(self.store.db.execute('SELECT scope FROM scratchpads').fetchone()[0], 'contact')

    def test_committed_edit_survives_interrupted_reply_and_rejects_stale_updates(self):
        edit = dict(scope='personal', pad='focus', content='Explore rhyme')
        def interrupted(*args, **kwargs):
            writer = next(t for t in self.api.turn_tools if t.name == 'update_scratchpad')
            self.assertTrue(json.loads(writer.call(edit))['changed'])
            raise RuntimeError('Synthetic interruption')
        with patch.object(self.api, 'reply', side_effect=interrupted), self.assertRaisesRegex(RuntimeError, 'Synthetic'):
            self.chat.turn('Set your own focus.')
        self.assertFalse(self.chat.history)
        old = next(t for t in self.api.turn_tools if t.name == 'update_scratchpad')
        self.open_chat()
        self.turn(dict(edit, content='Learn acrostics'))
        self.assertEqual(self.metadata['personal_scratchpads']['focus']['content'], edit['content'])
        self.assertFalse(json.loads(old.call(dict(edit, content='Stale')))['success'])
        self.assertEqual(self.store.db.execute('SELECT content FROM scratchpads').fetchone()[0], 'Learn acrostics')
