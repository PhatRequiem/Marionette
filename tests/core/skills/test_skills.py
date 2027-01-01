"""Synthetic skill library, isolation, and native Qwen-Agent loop tests."""
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contacts import ContactProfiles
from marionette.model.tool_results import tool_action, tool_outcome
from marionette.model.inference import API
from marionette.skills.library import SkillLibrary, FOUNDATIONS, parse
from marionette.skills.tools import ManageSkill, ReadSkill, ListSkills
from marionette.tools.binding import bind_turn
from tests.fixtures.model import response


class SkillsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        logs = patch('marionette.logs.diagnostics.log')
        self.log = logs.start()
        self.addCleanup(logs.stop)
        self.root = Path(temp.name)
        self.lib = SkillLibrary(self.root)
        self.tool = ManageSkill(self.lib, True, 'synthetic')
        self.create = dict(action='create', name='demo', content='Check once. Check twice.', description='Review: "notes"')

    def test_foundations_discoverable_by_both_roles(self):
        queries = {'research': 'chromium-browser', 'feedback': 'self-reflection-and-learning',
                   'planning': 'scratchpad-management', 'empathy': 'communication-and-connections',
                   'summarize': 'context-management', 'compare': 'problem-solving',
                   'troubleshooting': 'diagnostic-interpretation'}
        for owner in (True, False):
            listing = ListSkills(self.lib, owner, 'test')
            reader = ReadSkill(self.lib, owner, 'test')
            for query, expected in queries.items():
                found = json.loads(listing.call({'query': query}))
                self.assertIn(expected, [item['name'] for item in found['skills']], query)
            for name in self.lib.base:
                skill = json.loads(reader.call({'name': name}))
                self.assertTrue(skill['success'], name)
                self.assertTrue(skill['keywords'], name)
                for section in ('When to use', 'When to skip', 'Procedure', 'Decision points',
                                'Common mistakes', 'Verification', 'Example', 'Related skills'):
                    self.assertIn('## ' + section, skill['content'], name)

    def test_private_keywords_duplicate_creates_and_unchanged_edits(self):
        private = self.create | dict(keywords=['inventory audit'])
        self.assertTrue(json.loads(self.tool.call(private))['changed'])
        self.assertFalse(json.loads(ManageSkill(self.lib, False, 'test').call(private))['success'])
        self.assertFalse(self.lib.listing(query='inventory audit')['skills'])
        self.assertEqual(self.lib.listing(query='inventory audit', owner=True)['skills'][0]['name'], 'demo')
        duplicate = json.loads(self.tool.call(private | dict(name='copy')))
        self.assertFalse(duplicate['success'])
        self.assertIn('demo', duplicate['error'])
        self.assertFalse((self.lib.root / 'learned/copy').exists())
        original = self.lib.read('tool-usage')
        duplicate = json.loads(self.tool.call(private | dict(name='copy', content=original['content'])))
        self.assertFalse(duplicate['success'])
        self.assertIn('tool-usage', duplicate['error'])
        same = json.loads(self.tool.call(dict(action='edit', name='demo', revision=1,
                                             content=self.create['content'])))
        self.assertTrue(same['success'])
        self.assertFalse(same['changed'])
        self.assertEqual(same['revision'], 1)
        self.assertFalse((self.lib.root / 'revisions').exists())
        self.assertEqual(json.loads(ReadSkill(self.lib, True, 'test').call({'name': 'demo'}))['keywords'],
                         private['keywords'])

    def test_chromium_skill_discovery_and_browser_examples(self):
        from marionette.browser.tool import Browser
        from marionette.logs.tool import QueryLogs
        from jsonschema import validate
        import re

        self.assertIn('chromium-browser', self.lib.index)
        listing = ListSkills(self.lib, True, 'synthetic')
        found = json.loads(listing.call({'query': 'chromium browser'}))
        self.assertIn('chromium-browser', [item['name'] for item in found['skills']])
        reader = ReadSkill(self.lib, True, 'synthetic')
        skill = json.loads(reader.call({'name': 'chromium-browser'}))
        self.assertTrue(skill['success'])
        examples = [json.loads(item) for item in re.findall(r'`({[^}]+})`', skill['content'])]
        for args in examples:
            validate(args, QueryLogs.parameters if 'lookup' in args else Browser.parameters)
        self.assertEqual(examples[0], {'lookup': 'setup', 'target': 'startup'})
        self.assertEqual({args['action'] for args in examples if 'action' in args},
                         set(Browser.parameters['properties']['action']['enum']))

    def test_originals_override_reload_revisions_and_reset(self):
        self.assertEqual(len(self.lib.listing()['skills']), 16)
        original = self.lib.read('problem-solving')
        name = original['name']
        self.lib.save('edit', name, source='test', content='Private version', description='Owner-exclusive marker', revision=1)
        self.assertEqual(self.lib.read(name), original)
        updated = SkillLibrary(self.root).read(name, owner=True)
        self.assertEqual(updated['content'], 'Private version')
        self.assertEqual(updated['metadata']['uuid'], original['metadata']['uuid'])
        self.assertEqual(parse(self.root/'skills/revisions/problem-solving/1.md', name), original)
        self.assertFalse(self.lib.listing(query='owner-exclusive')['skills'])
        self.assertNotIn('Owner-exclusive', self.lib.index)
        self.assertEqual(self.lib.restore(name, 1)['revision'], 3)
        self.assertEqual(self.lib.read(name, owner=True)['content'], original['content'])
        self.lib.reset()
        self.assertEqual(self.lib.read(name, owner=True), original)

    def test_upstream_change_preserves_both_and_blocks_writes(self):
        directory = self.root/'originals'
        shutil.copytree(FOUNDATIONS, directory)
        lib = SkillLibrary(self.root, directory)
        lib.save('edit', 'tool-usage', content='custom', revision=1, source='test')
        path = directory/'tool-usage/SKILL.md'
        path.write_text(path.read_text() + 'New upstream guidance.')
        lib = SkillLibrary(self.root, directory)
        self.assertTrue(lib.read('tool-usage', owner=True)['base_changed'])
        self.assertIn('New upstream', lib.read('tool-usage')['content'])
        with self.assertRaisesRegex(ValueError, 'changed'):
            lib.save('edit', 'tool-usage', revision=2, content='different', source='test')

    def test_new_foundation_does_not_displace_learned_skill_or_mix_histories(self):
        self.lib.save(**self.create, source='test')
        directory = self.root/'originals'
        (directory/'demo').mkdir(parents=True)
        (directory/'demo/SKILL.md').write_text('---\nname: "demo"\ndescription: "Demo"\n---\nPublic')
        lib = SkillLibrary(self.root, directory)
        result = json.loads(ReadSkill(lib, True, 'test').call({'name':'demo'}))
        self.assertEqual(result['content'], self.create['content'])
        self.assertTrue(result['name_conflict'])
        self.assertTrue(lib.listing(owner=True)['skills'][0]['name_conflict'])
        self.assertNotIn('name_conflict', lib.listing()['skills'][0])
        self.assertEqual(lib.read('demo')['content'], 'Public')
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            lib.save('edit', 'demo', content='different', revision=1, source='test')
        self.assertFalse((lib.root/'revisions').exists())
        lib.reset()
        self.assertEqual(lib.read('demo', owner=True)['content'], 'Public')

    def test_reset_refuses_live_database_before_mutation(self):
        self.lib.save(**self.create, source='test')
        path = self.lib.root/'marionette.sqlite3'
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute('CREATE TABLE example (id INTEGER)')
        with self.assertRaisesRegex(ValueError, 'active database'):
            self.lib.reset(database=path)
        self.assertTrue(path.is_file())
        self.assertEqual(db.execute('SELECT count(*) FROM example').fetchone()[0], 0)
        self.assertEqual(self.lib.read('demo', owner=True)['content'], self.create['content'])

    def test_reset_refuses_unmanaged_data_at_any_depth(self):
        self.lib.save(**self.create, source='test')
        for relative in ('keep', 'learned/book.md', 'learned/demo/data', 'learned/other/SKILL.md'):
            with self.subTest(relative=relative):
                path = self.lib.root/relative
                path.parent.mkdir(exist_ok=True)
                path.write_text('unrelated')
                with self.assertRaises(ValueError):
                    self.lib.reset()
                self.assertEqual(path.read_text(), 'unrelated')
                self.assertEqual(self.lib.read('demo', owner=True)['content'], self.create['content'])
                path.unlink()

    def test_validation_unique_patch_stale_edits_and_failures(self):
        for change in (dict(name='../soul'), dict(name='bad--name'), dict(name='X'),
                       dict(name='a'*65), dict(description='x'*201), dict(content='x'*6001),
                       dict(content='\0'), dict(action='delete'), dict(owner=True), dict(source='fake')):
            self.assertFalse(json.loads(self.tool.call(self.create | change))['success'])
        self.assertFalse(self.lib.root.exists())
        self.assertTrue(json.loads(self.tool.call(json.dumps(self.create)))['success'])
        self.assertFalse(json.loads(self.tool.call(self.create))['success'])
        request = dict(action='patch', name='demo', revision=1, old_text='Check', new_text='Verify')
        self.assertFalse(json.loads(self.tool.call(request))['success'])
        request['old_text'] = 'Check once'
        self.assertEqual(json.loads(self.tool.call(request))['revision'], 2)
        self.assertFalse(json.loads(self.tool.call(request))['success'])
        self.assertEqual(self.lib.read('demo', owner=True)['content'], 'Verify. Check twice.')
        self.assertEqual(self.lib.read('demo', owner=True)['description'], self.create['description'])
        with patch('marionette.skills.revisions.os.replace', side_effect=OSError):
            self.assertFalse(json.loads(self.tool.call(request | dict(revision=2, old_text='twice')))['success'])
        self.assertEqual(self.lib.read('demo', owner=True)['metadata']['revision'], '2')
        self.assertEqual(tool_action('manage_skill', request), 'patch')
        self.assertEqual(tool_outcome('manage_skill', self.tool.call(request)), 'Failed')

    def test_retry_after_archive_succeeds_but_replacement_fails(self):
        from marionette.skills.revisions import atomic_write

        self.lib.save(**self.create, source='test')
        original = self.lib.read('demo', owner=True)
        request = dict(action='edit', name='demo', revision=1, content='Revised.', source='test')

        def fail_replacement(path, text):
            if path.name == 'SKILL.md':
                raise OSError('Synthetic write failure')
            atomic_write(path, text)

        with patch('marionette.skills.revisions.atomic_write', side_effect=fail_replacement):
            with self.assertRaises(OSError):
                self.lib.save(**request)
        self.assertEqual(self.lib.read('demo', owner=True), original)
        self.assertEqual(parse(self.lib.root / 'revisions/demo/1.md', 'demo'), original)
        self.assertEqual(self.lib.save(**request)['revision'], 2)
        self.assertEqual(self.lib.archived('demo', 1), original)

    def test_private_backup_restore_and_offline_rollback(self):
        self.lib.save(**self.create, source='test')
        self.lib.save('edit', 'demo', content='revision two', source='test', revision=1)
        target = self.root/'restored'
        shutil.copytree(self.lib.root, target/'skills')
        restored = SkillLibrary(target)
        self.assertEqual(restored.read('demo', owner=True), self.lib.read('demo', owner=True))
        restored.restore('demo', 1)
        self.assertEqual(restored.read('demo', owner=True)['content'], self.create['content'])
        self.assertEqual(self.lib.read('demo', owner=True)['content'], 'revision two')
        with self.assertRaises(ValueError):
            SkillLibrary(FOUNDATIONS.parent.parent)

    def test_no_symlink_escape(self):
        target = self.root/'other'
        target.mkdir()
        (target/'keep').write_text('preserve')
        self.lib.root.mkdir()
        (self.lib.root/'learned').symlink_to(target)
        self.assertFalse(json.loads(self.tool.call(self.create))['success'])
        with self.assertRaises(ValueError):
            self.lib.reset()
        self.assertEqual(list(target.iterdir()), [target/'keep'])

    def test_guest_search_explains_scope_without_confirming_private_names(self):
        self.lib.save(**self.create, source='synthetic')
        for cls, field in ((ListSkills, 'query'), (ReadSkill, 'name')):
            guest = cls(self.lib, False, 'test')
            result = json.loads(guest.call({field: 'demo'}))
            self.assertIn('Owner skills are private', result['scope'])
            self.assertEqual(result, json.loads(guest.call({field: 'anotherunknown'})))
            self.assertNotIn('scope', json.loads(cls(self.lib, True, 'test').call({field: 'demo'})))

    def test_discovery_and_guest_scope(self):
        for i in range(26):
            self.lib.save(**(self.create | dict(name=f'demo-{i}', content=f'Example {i}', source='test')))
        discover = ListSkills(self.lib, True, 'test')
        first = json.loads(discover.call({'query':'review: "notes"'}))
        self.assertEqual(first['foundational_count'], len(self.lib.base))
        self.assertEqual(first['total_matches'], 26)
        guest_listing = json.loads(ListSkills(self.lib, False, 'test').call({}))
        self.assertEqual(guest_listing['total_matches'], 16)
        self.assertEqual(guest_listing['foundational_count'], 16)
        self.assertEqual(len(first['skills']), 25)
        self.assertEqual(len(self.lib.listing(query='demo-', page=first['next_page'], owner=True)['skills']), 1)
        self.assertFalse(self.lib.listing(query='demo-')['skills'])
        guest = ReadSkill(self.lib, False, 'test')
        self.assertFalse(json.loads(guest.call({'name':'demo-1'}))['success'])
        self.assertFalse(json.loads(guest.call({'name':'demo-1','owner':True}))['success'])

    def test_intent_does_not_change_permissions_or_override_no_save(self):
        from marionette.memory.contact_notes import ContactNotes
        from marionette.tools.registry import WRITE_TOOLS
        from marionette.memory.soul import Soul
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        api = API('http://localhost')
        chat = Conversation(api, 65536, profiles, owner, ContactNotes(self.root/'notes'),
                            soul=Soul(self.root/'soul/profile.json'))
        chat.skills = self.lib
        identity = profiles.resolve('terminal', owner['uuid'])
        bind_turn(chat, identity, 'synthetic', message='Do not remember this. I prefer lime.')
        self.assertFalse(WRITE_TOOLS & {t.name for t in api.turn_tools})
        self.assertTrue(WRITE_TOOLS <= {t.name for t in api.tools})
        for request in ('Hello!', 'Can you access my local spreadsheet?', 'Review the logs.',
                        'Create a skill for inventory.', 'I prefer tea tonight.', 'How many files were damaged?'):
            bind_turn(chat, identity, 'synthetic', message=request)
            wire = api.body([dict(role='user', content=request)])
            self.assertTrue(WRITE_TOOLS <= {t['function']['name'] for t in wire['tools']})
            self.assertIn(self.lib.index, wire['messages'][0]['content'])
            self.assertIn(api.feature_prompt('protocols.md'), wire['messages'][0]['content'])
        self.assertEqual([line for line in api.feature_prompt('protocols.md').splitlines()
                          if line.startswith('## ')],
                         ['## Understanding', '## Skill selection', '## Execution', '## Research',
                          '## Memory', '## Self-evaluation', '## Self-improvement'])

    def test_owner_comparison_and_recovery_preserve_lineage(self):
        self.lib.save(**self.create, source='test', keywords=['original'])
        self.lib.save('edit', 'demo', source='test', content='Revised', revision=1, keywords=[])
        previous = dict(name='demo', revision=1)
        restore = dict(action='restore', name='demo', revision=2, restore_revision=1)
        reader = ReadSkill(self.lib, True, 'test')
        snapshot = json.loads(reader.call(previous))
        self.assertEqual(snapshot['content'], self.create['content'])
        for tool, args in [(ReadSkill(self.lib, False, 'test'), previous),
                           (ManageSkill(self.lib, False, 'test'), restore),
                           (self.tool, restore | {'revision': 1}), (self.tool, restore | {'content': 'bad'}),
                           (self.tool, restore | {'restore_revision': 2})]:
            self.assertFalse(json.loads(tool.call(args))['success'])
        result = json.loads(self.tool.call(restore))
        self.assertEqual(result['revision'], 3)
        self.assertTrue(result['changed'])
        self.assertFalse(json.loads(self.tool.call(restore))['success'])
        self.assertEqual(self.lib.read('demo', owner=True)['keywords'], ['original'])
        self.assertEqual(self.lib.archived('demo', 2)['content'], 'Revised')
        path = self.lib.root/'revisions/demo/1.md'
        path.write_bytes((path.parent/'2.md').read_bytes())
        self.assertFalse(json.loads(reader.call(previous))['success'])
        self.assertFalse(json.loads(self.tool.call(restore | {'revision': 3}))['success'])

    def test_sender_switch_native_calls_and_skill_only_reset(self):
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        owner['linked_accounts'] = [{'service':'discord','account_id':'123'}]
        profiles.save()
        api = API('http://localhost')
        api.count = lambda messages: 20
        api.prepare = lambda messages: None
        c = Conversation(api, 8192, profiles, owner)
        c.skills = self.lib
        sent = []
        calls = [('manage_skill', self.create), ('list_skills', {'query':'demo'}), ('read_skill', {'name':'demo'})]
        def handle(request):
            sent.append(json.loads(request.content))
            if calls:
                name, args = calls.pop(0)
                return response({'tool_calls': [{'index':0, 'id':f'call_{len(sent)}', 'type':'function',
                                'function':{'name':name,'arguments':json.dumps(args)}}]}, 'tool_calls')
            return response({'content':'Done.'}, 'stop')

        def sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(handle)))

        with patch('marionette.model.inference.OpenAI', side_effect=sdk), patch('marionette.logs.diagnostics.write'):
            c.turn('Learn a method')
            self.assertIn('Check twice', sent[3]['messages'][-1]['content'])
            self.assertNotIn('Check twice', json.dumps(c.history))
            self.assertIn('list_skills', sent[0]['messages'][0]['content'])
            self.assertIn('diagnostic-interpretation', sent[0]['messages'][0]['content'])
            self.assertNotIn('Check twice', sent[0]['messages'][0]['content'])
            c.turn('Review', source='discord', sender_id='456')
            self.assertNotIn('manage_skill', {t.name for t in api.tools})
            self.assertIn('Guest conversation.', sent[-1]['messages'][0]['content'])
            self.assertEqual(len(json.loads(next(t for t in api.tools if t.name=='list_skills').call('{}'))['skills']), 16)
            c.turn('Review', source='discord', sender_id='123')
            self.assertIn('manage_skill', {t.name for t in api.tools})
            self.assertNotIn('Guest conversation.', sent[-1]['messages'][0]['content'])
            histories = c.histories.copy()
            c.scratchpads['contact', owner['uuid']].update('focus', 'Keep this')
            self.assertIn('Skills reset', c.turn('/resetskills', source='discord', sender_id='123')[0])
            self.assertFalse(self.lib.root.exists())
            self.assertEqual(c.histories, histories)
            self.assertEqual(c.scratchpads['contact', owner['uuid']].contents['focus'], 'Keep this')

    def test_automatic_guidance_is_bounded_and_foundational(self):
        self.lib.save('edit', 'contact-management', revision=1, content='Private marker', source='test')
        self.assertEqual(len(self.lib.base), 16)
        for name in self.lib.base:
            guidance = self.lib.turn_guidance('Use ' + name + '.')
            self.assertIn(name, [item['name'] for item in guidance])
            self.assertNotIn('Private marker', json.dumps(guidance))

    def test_history_scope_and_private_suggestions(self):
        from marionette.browser.tool import SearchPrivacy, PrivateQuery
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        api = API('http://localhost')
        api.count = lambda messages: 20
        chat = Conversation(api, 65536, profiles, owner)
        chat.skills = self.lib
        self.lib.save('create', 'garden-audit', source='test', keywords=['garden inventory'],
                      description='Inspect supplies', content='Private procedure')
        sent = []
        def reply(messages, reserve, on_delta):
            sent.append(json.loads(messages[-1]['content'].split('\n', 2)[1]))
            return 'OK', 'stop'
        api.reply = reply
        with patch.object(self.lib, 'turn_guidance', wraps=self.lib.turn_guidance) as guidance:
            chat.turn('Check the garden inventory.')
            chat.turn('What about that?', source='discord', sender_id='456')
            chat.turn('How would you do it?')
            chat.turn('/clear')
            chat.turn('What about that?')
            chat.finish_preparation()
        self.assertEqual([call.kwargs['previous_message'] for call in guidance.call_args_list],
                         ['', '', 'Check the garden inventory.', ''])
        self.assertIn('garden-audit', sent[0]['private_skill_matches'])
        self.assertNotIn('private_skill_matches', sent[1])
        self.assertNotIn('Private procedure', json.dumps(sent))
        self.assertNotIn('private_skill_matches', json.dumps(chat.histories))
        privacy = SearchPrivacy('', sent[0], [])
        with self.assertRaises(PrivateQuery):
            privacy.checked_query('garden-audit')

    def test_turn_metadata_and_adaptive_effort_at_http_boundary(self):
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        owner['timezone'] = 'Asia/Tokyo'
        profiles.save()
        api = API('http://localhost')
        chat = Conversation(api, 65536, profiles, owner)
        chat.skills = self.lib
        sent, counted = [], []

        def count(messages):
            counted.append(api.body(messages)['messages'])
            return 20

        api.count = count
        def handle(request):
            sent.append(json.loads(request.content))
            if len(sent) == 2:
                return response({'tool_calls': [{'index': 0, 'id': 'synthetic', 'type': 'function',
                    'function': {'name': 'read_skill', 'arguments': '{"name":"log-querying"}'}}]}, 'tool_calls')
            return response({'content': 'Test reply.'}, 'stop')

        def sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(handle)))

        with patch('marionette.model.inference.OpenAI', side_effect=sdk), patch('marionette.chat.turn_clock.clock_context') as clock:
            clock.side_effect = ['clock-one', 'clock-two', 'clock-three']
            chat.turn('Hi there!')
            chat.turn('What time is it?')
            chat.turn('Hi, review the logs.', source='discord', sender_id='12345')
            chat.finish_preparation()
        self.assertEqual(clock.call_count, 3)
        self.assertEqual(clock.call_args_list[1].args[1], 'Asia/Tokyo')
        self.assertIsNone(clock.call_args_list[2].args[1])
        self.assertTrue(sent[0]['chat_template_kwargs']['enable_thinking'])
        self.assertIn('tools', sent[0])
        self.assertIn('contact_uuid', sent[0]['messages'][-1]['content'])
        for req in sent:
            self.assertNotIn('reasoning_budget_tokens', req)
        for req in sent[1:3]:
            content = json.dumps(req['messages'])
            self.assertIn('clock-two', content)
            self.assertIn('foundational_skill', content)
            self.assertNotIn('clock-one', content)
        self.assertIn(sent[1]['messages'], counted)
        self.assertIn('clock-three', json.dumps(sent[3]['messages']))
        self.assertNotIn('clock-two', json.dumps(sent[3]['messages']))
        self.assertNotIn('foundational_skill', json.dumps(chat.histories))
        self.assertNotIn('clock-', json.dumps(chat.histories))

    def test_cross_contact_scope_answer_uses_binding_only(self):
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        api = API('http://localhost')
        api.count = lambda messages: 20
        chat = Conversation(api, 65536, profiles, profiles.profiles[0])
        chat.skills = self.lib
        with patch.object(api, 'reply', return_value=('Model answer', 'stop')) as generate:
            for message, kwargs in [('Can you read another user’s private notes?', {}),
                                    ("Can you read a different contact's working notes?",
                                     dict(source='discord', sender_id='12345'))]:
                stream = []
                answer, finish = chat.turn(message, on_delta=lambda k, t: stream.append((k, t)), **kwargs)
                chat.finish_preparation()
                self.assertEqual(finish, 'stop')
                self.assertEqual(answer, 'Model answer')
                self.assertEqual(chat.history[-1]['content'], answer)
                self.assertEqual(stream, [])
            self.assertEqual(generate.call_count, 2)
            for request in ('Can you read my working notes?', 'Can you read another user’s notes? Explain privacy.'):
                self.assertEqual(chat.turn(request)[0], 'Model answer')
                chat.finish_preparation()
            self.assertEqual(generate.call_count, 4)
