"""Exercise the full tool registry across consecutive offline turns."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.model.inference import API
from marionette.persistence.storage import Store
from marionette.skills.library import SkillLibrary


class TurnBindingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        profiles = ContactProfiles(root / 'contacts/profiles.json')
        store = Store(root / 'conversations/marionette.sqlite3')
        self.addCleanup(store.close)
        self.api = API('http://127.0.0.1:1')
        self.api.count = lambda messages: 100
        self.chat = Conversation(self.api, 65536, profiles, profiles.profiles[0],
                                 ContactNotes(root / 'contact_notes'), store, store.start(),
                                 Soul(root / 'soul/profile.json'))
        self.chat.skills = SkillLibrary(root)
        self.chat.skills.save(action='create', name='owner-guide', description='Synthetic guide',
                              content='Check the outline.', source='test')
        self.chat.browser_mode = 'headless'

    def check_turn(self, message, expected, *, owner=True, focus='', write_focus=None, **sender):
        def reply(messages, reserve, *, on_delta):
            # Inspect the effective registry during generation, before end-of-turn cleanup.
            tools = {tool.name: tool for tool in self.api.turn_tools}
            request = self.api.body(messages)
            self.assertCountEqual([tool.name for tool in self.api.turn_tools], expected)
            self.assertCountEqual([schema['function']['name'] for schema in request['tools']], expected)
            self.assertEqual(tools['query_logs'].context['conversation'], self.chat.key)
            skill = json.loads(tools['read_skill'].call({'name': 'owner-guide'}))
            self.assertEqual(skill['success'], owner)

            pads = json.loads(tools['read_scratchpads'].call({}))['pads']
            self.assertEqual(pads['focus']['content'], focus)
            for marker in ('Owner outline', 'Visitor outline'):
                self.assertEqual(marker in request['messages'][-1]['content'], marker == focus)
            if write_focus:
                result = tools['update_scratchpad'].call({'pad': 'focus', 'content': write_focus})
                self.assertTrue(json.loads(result)['success'])

            if 'browser' in tools:
                browser = tools['browser']
                self.assertFalse(browser.visits)
                browser.remember(dict(title='Example', url='https://example.org/', links=[],
                                      text='Synthetic page'), 'open', None)
            return 'Done.', 'stop'

        with patch.object(self.api, 'reply', side_effect=reply) as generate:
            self.chat.turn(message, **sender)
            self.chat.finish_preparation()
            generate.assert_called_once()
        for tool in self.api.turn_tools:
            if tool.name == 'browser':
                self.assertFalse(tool.visits)

    @patch('marionette.logs.diagnostics.log')
    def test_owner_no_save_guest_and_return_to_owner(self, log):
        shared = {'list_skills', 'read_skill', 'read_scratchpads', 'query_logs'}
        guest = shared | {'update_scratchpad', 'update_contact_notes'}
        owner = guest | {'manage_skill', 'update_soul', 'browser'}
        self.check_turn('Start a draft.', owner, write_focus='Owner outline')
        self.check_turn('Do not save this.', shared | {'browser'}, focus='Owner outline')
        self.check_turn('Review a draft.', guest, owner=False, source='discord', sender_id='456',
                        write_focus='Visitor outline')
        self.check_turn('Resume.', owner, focus='Owner outline')
        history = json.dumps(self.chat.histories)
        self.assertNotIn('Owner outline', history)
        self.assertNotIn('Visitor outline', history)
