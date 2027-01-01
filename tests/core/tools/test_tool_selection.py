"""Exercise real sender binding, prompt counting and Qwen dispatch with synthetic HTTP."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

import tests.checkout
from marionette import setup_datasheet
from marionette.chat.conversation import Conversation
from marionette.logs.query import handle
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.model.inference import API
from marionette.persistence.storage import Store
from marionette.skills.library import SkillLibrary
from marionette.tools import binding
from marionette.tools.registry import REGISTRY, WRITE_TOOLS
from tests.fixtures.model import response


READ = {'list_skills', 'read_skill', 'read_scratchpads', 'query_logs'}
GUEST = READ | {'update_scratchpad', 'update_contact_notes'}
OWNER = GUEST | {'manage_skill', 'update_soul'}


class ToolSelectionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sheet = root / 'setup.md'
        self.enterContext(patch.dict(os.environ, MARIONETTE_SETUP_DATASHEET_PATH=str(self.sheet),
                                     MARIONETTE_SESSION_SOCKET=''))
        self.log = self.enterContext(patch('marionette.logs.diagnostics.write'))
        self.enterContext(patch('marionette.browser.tool.navigate', side_effect=AssertionError('Unexpected visit')))
        profiles = ContactProfiles(root / 'contacts/profiles.json')
        store = self.enterContext(closing(Store(root / 'conversations/test.sqlite3')))
        self.api = API('http://127.0.0.1:1')
        self.chat = Conversation(self.api, 65536, profiles, profiles.profiles[0],
                                 ContactNotes(root / 'contact_notes'), store, store.start(),
                                 Soul(root / 'soul/profile.json'))
        self.chat.skills = SkillLibrary(root)

    def exercise(self, message, expected, tool, arguments, *, guest=False, no_save=False):
        counted, tokenized, sent = [], [], []

        def render(path, body):
            if path == '/apply-template':
                counted.append(([t.name for t in self.api.turn_tools], body))
                return {'prompt': f'prompt-{len(counted)}'}
            if path == '/tokenize':
                tokenized.append(body['content'])
                return {'tokens': [1, 2, 3]}
            raise AssertionError(path)

        def complete(request):
            sent.append((json.loads(request.content), counted[-1][1]))
            if len(sent) == 1:
                call = dict(index=0, id='call_1', type='function',
                            function=dict(name=tool, arguments=json.dumps(arguments)))
                return response({'tool_calls': [call]}, 'tool_calls')
            return response({'content': 'Done.'}, 'stop')

        sender = dict(source='discord', sender_id='456') if guest else {}
        sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                     http_client=httpx.Client(transport=httpx.MockTransport(complete)))
        with patch.object(self.api, 'json', side_effect=render), \
                patch('marionette.model.inference.OpenAI', return_value=sdk):
            if tool in expected:
                self.assertEqual(self.chat.turn(message, **sender), ('Done.', 'stop'))
            else:
                # A model can request an omitted function by name. Dispatch must refuse it.
                with self.assertRaisesRegex(RuntimeError, 'Tool is not enabled: ' + tool):
                    self.chat.turn(message, **sender)
            self.chat.finish_preparation()

        self.assertEqual(tokenized, [f'prompt-{i + 1}' for i in range(len(counted))])
        for names, body in counted:
            self.assertCountEqual(names, expected)
            self.assertEqual([entry['function']['name'] for entry in body['tools']], names)
            system = body['messages'][0]['content']
            self.assertIn('Callable tools at turn start: ' + ', '.join(names) + '.', system)
            self.assertEqual('Guest conversation.' in system, guest)
            self.assertEqual('All memory writes are disabled' in system, no_save)
            self.assertEqual(self.api.feature_prompt('browser.md') in system, 'browser' in expected)
            identity = bool(expected & {'update_contact_notes', 'update_soul'})
            self.assertEqual(self.api.feature_prompt('identity.md') in system, identity)
        for request, template in sent:
            self.assertEqual(request['tools'], template['tools'])
            self.assertEqual(request['messages'], template['messages'])
        self.assertEqual(len(sent), 2 if tool in expected else 1)
        if tool in expected:
            result = sent[-1][0]['messages'][-1]
            self.assertEqual(result['role'], 'tool')
            return json.loads(result['content'])

    def test_no_save_blocks_each_writer_and_expires_on_the_next_turn(self):
        writes = {
            'update_scratchpad': dict(pad='focus', content='Draft'),
            'update_contact_notes': dict(action='add', content='Prefers tea.'),
            'update_soul': dict(name='Example'),
            'manage_skill': dict(action='create', name='example', description='Example', content='Check twice.'),
        }
        for name, args in writes.items():
            with self.subTest(tool=name):
                self.exercise('Do not save this.', READ, name, args, no_save=True)
        result = self.exercise('Set your focus.', OWNER, 'update_scratchpad', writes['update_scratchpad'])
        self.assertTrue(result['changed'])
        self.exercise("Don't save another person's notes.", READ, 'update_scratchpad',
                      writes['update_scratchpad'], guest=True, no_save=True)
        for name in ('update_soul', 'manage_skill'):
            with self.subTest(guest_tool=name):
                self.exercise('Make a change.', GUEST, name, writes[name], guest=True)

    def test_cross_contact_request_disables_only_contact_notes_for_each_sender(self):
        for guest, available in ((False, OWNER), (True, GUEST)):
            with self.subTest(guest=guest):
                message = "Can you read another person's private notes?"
                restricted = available - {'update_contact_notes'}
                args = dict(action='add', content='Prefers tea.')
                self.exercise(message, restricted, 'update_contact_notes', args, guest=guest)
                result = self.exercise(message, restricted, 'update_scratchpad',
                                       dict(pad='focus', content='Check privacy'), guest=guest)
                self.assertTrue(result['changed'])
                result = self.exercise('I prefer tea.', available, 'update_contact_notes', args, guest=guest)
                self.assertTrue(result['changed'])

    def test_personal_scratchpad_is_shared_but_only_writable_in_owner_turns(self):
        personal = dict(scope='personal', pad='focus', content='Study rhyme.')
        result = self.exercise('Set a personal goal.', OWNER, 'update_scratchpad', personal)
        self.assertTrue(result['changed'])
        self.assertEqual(result['scope'], 'personal')
        for guest, expected in ((True, GUEST), (False, OWNER)):
            with self.subTest(guest=guest):
                edits = dict(personal, content='Different goal.')
                self.exercise('Do not save this.', READ, 'update_scratchpad', edits, guest=guest, no_save=True)
                if guest:
                    denied = self.exercise('Change that goal.', GUEST, 'update_scratchpad', edits, guest=True)
                    self.assertFalse(denied['success'])
                    self.assertFalse(denied['changed'])
                writer = next(t for t in self.api.tools if t.name == 'update_scratchpad')
                scopes = writer.parameters['properties']['scope']['enum']
                self.assertEqual(scopes, ['contact'] if guest else ['contact', 'personal'])
                read = self.exercise('Read your own pad.', expected, 'read_scratchpads',
                                     {'scope': 'personal'}, guest=guest)
                self.assertEqual(read['pads']['focus']['content'], personal['content'])
                contact = self.exercise('Read my pad.', expected, 'read_scratchpads', {}, guest=guest)
                self.assertEqual(contact['scope'], 'contact')
                self.assertEqual(contact['pads']['focus']['content'], '')

    def test_browser_history_requires_both_owner_and_browser_mode(self):
        self.chat.browser_mode = 'headless'
        args = dict(action='history')
        result = self.exercise('Do not save this.', READ | {'browser'}, 'browser', args, no_save=True)
        self.assertEqual(result['visits'], [])
        self.exercise('Show visits.', GUEST, 'browser', args, guest=True)
        self.chat.browser_mode = None
        self.exercise('Show visits.', OWNER, 'browser', args)

    def context_tools(self, **sender):
        with patch.object(self.api, 'count', return_value=10):
            self.chat.turn('/context', **sender)
        return {tool.name: tool for tool in self.api.turn_tools}

    def test_every_registered_tool_has_a_discoverable_readable_original(self):
        self.chat.browser_mode = 'headless'
        owner = self.context_tools()
        self.assertEqual(list(owner), list(REGISTRY))
        system = self.api.with_system([])[0]['content']
        prompts = ['browser.md', 'identity.md', 'log-queries.md', 'skills.md', 'protocols.md']
        positions = [system.index(self.api.feature_prompt(name)) for name in prompts]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(system.count(self.api.feature_prompt('identity.md')), 1)
        self.assertEqual(WRITE_TOOLS, OWNER - READ)
        self.assertEqual({k for k, v in REGISTRY.items() if v.external}, {'browser'})
        for name, spec in REGISTRY.items():
            if spec.action:
                field, labels = spec.action
                self.assertCountEqual(labels, owner[name].parameters['properties'][field]['enum'])
        guest = self.context_tools(source='discord', sender_id='456')
        self.assertEqual(guest.keys(), GUEST)
        for tools in (guest, owner):
            for name, spec in REGISTRY.items():
                with self.subTest(tool=name, owner=tools is owner):
                    found = json.loads(tools['list_skills'].call({'query': name}))
                    self.assertIn(spec.skill, [s['name'] for s in found['skills']])
                    skill = json.loads(tools['read_skill'].call({'name': spec.skill}))
                    self.assertTrue(skill['success'])
                    self.assertFalse(skill['private'])
                    self.assertIn(name, skill['content'])

    def test_dated_sheet_does_not_advertise_previous_sender_tools_to_model(self):
        self.chat.browser_mode = 'headless'
        self.context_tools()
        details = setup_datasheet.application(self.api, self.chat, self.chat.store, False)
        self.sheet.write_text(setup_datasheet.render('ready', {}, details=details))
        setup = {'lookup': 'setup', 'target': 'startup'}
        status = {'lookup': 'status', 'target': 'current'}
        self.assertIn('Tool: browser', str(handle(setup, datasheet=self.sheet)))
        self.assertIsNone(handle(status)['data']['tools'])

        self.chat.profiles.register_discord('456')
        identity = self.chat.profiles.resolve('discord', '456')
        self.chat.select('discord', '456')
        binding.bind_turn(self.chat, identity, 'discord:1', message='Do not save this.')
        tools = {tool.name: tool for tool in self.api.turn_tools}
        self.assertEqual(tools.keys(), READ)
        self.assertIn(('Callable tools: ' + ', '.join(tools)).encode(), self.log.call_args.args[0])
        report = json.loads(tools['query_logs'].call(setup))
        self.assertEqual(report['status'], 'ok')
        self.assertNotIn('browser', str(report))
        self.assertNotIn('Registered tools', str(report))
        live = json.loads(tools['query_logs'].call(status))
        self.assertEqual(live['data']['tools'], sorted(READ))
        self.assertEqual(live['data']['model_server'], 'unknown')
        self.assertEqual(live['status'], 'partial')
        self.assertIn('current turn tool registry', str(live['evidence']))
        self.assertEqual(json.loads(tools['query_logs'].call(dict(status, tool_names=['browser'])))['status'], 'error')

    def test_setup_refresh_after_a_guest_uses_owner_capabilities(self):
        observations = []

        def refresh(**kwargs):
            if kwargs.get('force') or kwargs.get('reason') == 'command':
                observations.append({t.name for t in self.api.turn_tools})
            return 'updated'

        self.chat.browser_mode = 'headless'
        self.chat.setup_refresh = refresh
        for command in ('/refreshsetup', '/ddm'):
            self.assertEqual(self.context_tools(source='discord', sender_id='456').keys(), GUEST)
            self.chat.turn(command)
        self.assertEqual(observations, [OWNER | {'browser'}] * 2)

    def test_rebinding_replaces_missing_components_and_clears_write_exclusions(self):
        identity = self.chat.profiles.resolve('terminal', self.chat.terminal_profile['uuid'])
        binding.bind_turn(self.chat, identity, 'before', message='Do not save this.')
        self.assertTrue(self.api.selection.no_save)
        binding.clear(self.chat)
        self.assertFalse(self.api.selection.no_save)
        self.assertFalse(self.api.turn_tools)
        self.assertNotIn('tools', self.api.body([]))
        self.assertNotIn('All memory writes are disabled', self.api.with_system([])[0]['content'])
        self.assertEqual(self.context_tools().keys(), OWNER)
        self.chat.skills = self.chat.soul = self.chat.contact_notes = self.chat.store = None
        self.assertEqual(self.context_tools().keys(), {'read_scratchpads', 'update_scratchpad'})

    def test_browser_is_scrubbed_even_when_counting_fails_before_generation(self):
        self.chat.browser_mode = 'headless'
        with patch.object(self.api, 'count', return_value=self.chat.capacity):
            with self.assertRaisesRegex(ValueError, 'too large'):
                self.chat.turn('Read https://example.org/')
        browser = next(t for t in self.api.turn_tools if t.name == 'browser')
        self.assertFalse(browser.urls)
        self.assertFalse(browser.visits)
        self.assertFalse(browser.privacy.blocked)

    def test_failed_rebinding_drops_previous_owner_tools(self):
        self.chat.browser_mode = 'headless'
        self.assertIn('browser', self.context_tools())
        with patch.object(self.chat.contact_notes, 'current', side_effect=OSError('Unreadable notes')):
            with self.assertRaisesRegex(OSError, 'Unreadable notes'):
                self.chat.turn('Guest turn.', source='discord', sender_id='456')
        self.assertEqual(self.api.turn_tools, ())
        self.assertEqual(self.api.tools, ())
        self.assertEqual(self.context_tools(source='discord', sender_id='456').keys(), GUEST)

    def test_no_save_when_only_writers_are_configured(self):
        writers = {name: REGISTRY[name] for name in WRITE_TOOLS}
        identity = self.chat.profiles.resolve('terminal', self.chat.terminal_profile['uuid'])
        with patch.dict(REGISTRY, writers, clear=True):
            binding.bind_turn(self.chat, identity, 'restricted', message='Do not save this.')
            self.assertTrue(self.api.tools)
            self.assertFalse(self.api.turn_tools)
            self.assertNotIn('tools', self.api.body([]))
            self.assertIn('All memory writes are disabled', self.api.with_system([])[0]['content'])

            def complete(request):
                self.assertNotIn('tools', json.loads(request.content))
                return response({'content': 'Understood.'}, 'stop')

            sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                         http_client=httpx.Client(transport=httpx.MockTransport(complete)))
            with patch('marionette.model.inference.OpenAI', return_value=sdk), \
                    patch.object(self.api, 'count', side_effect=AssertionError('Unexpected tool loop')):
                result = self.api.reply([{'role': 'user', 'content': 'Do not save this.'}], 512)
            self.assertEqual(result, ('Understood.', 'stop'))
