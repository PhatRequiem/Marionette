"""Synthetic skill library, isolation, and native Qwen-Agent loop tests."""
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from contacts import ContactProfiles
from conversation import Conversation
from coordination import tool_action, tool_outcome
from inference import API
from skill_tools import ManageSkill, ReadSkill, ListSkills
from skills import SkillLibrary, FOUNDATIONS, parse
from test_coordination import response


class SkillsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        logs = patch('diagnostics.log')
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
        from browser_tool import Browser
        from log_tool import QueryLogs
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
        with patch('skills.os.replace', side_effect=OSError):
            self.assertFalse(json.loads(self.tool.call(request | dict(revision=2, old_text='twice')))['success'])
        self.assertEqual(self.lib.read('demo', owner=True)['metadata']['revision'], '2')
        self.assertEqual(tool_action('manage_skill', request), 'patch')
        self.assertEqual(tool_outcome('manage_skill', self.tool.call(request)), 'Failed')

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

    def test_discovery_and_guest_scope(self):
        for i in range(26):
            self.lib.save(**(self.create | dict(name=f'demo-{i}', content=f'Example {i}', source='test')))
        discover = ListSkills(self.lib, True, 'test')
        first = json.loads(discover.call({'query':'review: "notes"'}))
        self.assertEqual(len(first['skills']), 25)
        self.assertEqual(len(self.lib.listing(query='demo-', page=first['next_page'], owner=True)['skills']), 1)
        self.assertFalse(self.lib.listing(query='demo-')['skills'])
        guest = ReadSkill(self.lib, False, 'test')
        self.assertFalse(json.loads(guest.call({'name':'demo-1'}))['success'])
        self.assertFalse(json.loads(guest.call({'name':'demo-1','owner':True}))['success'])

    def test_profile_tools_scoped_away_from_skill_work_and_restored(self):
        from contact_notes import ContactNotes
        from soul import Soul
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        identity = profiles.resolve('terminal', owner['uuid'])
        api = API('http://localhost')
        c = Conversation(api, 65536, profiles, owner, ContactNotes(self.root/'notes'),
                         soul=Soul(self.root/'soul/profile.json'))
        c.skills = self.lib
        profile_tools = {'update_contact_notes', 'update_soul'}
        for message in ('Correct garden-audit to check for cracks.', 'Verify garden-audit says to check drainage.',
                        'Create a skill for inventory.'):
            c.bind_turn(identity, 'synthetic', message=message)
            names = {t.name for t in api.tools}
            self.assertFalse(profile_tools & names)
            self.assertIn('manage_skill', names)
        for message in ('Read soul-management and update your name.', 'I prefer blue.', 'Hello!'):
            c.bind_turn(identity, 'synthetic', message=message)
            self.assertTrue(profile_tools <= {t.name for t in api.tools})

    def test_impersonal_question_filters_profile_writes_on_the_wire_only(self):
        from contact_notes import ContactNotes
        from soul import Soul
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        identity = profiles.resolve('terminal', owner['uuid'])
        api = API('http://localhost')
        chat = Conversation(api, 65536, profiles, owner, ContactNotes(self.root/'notes'),
                            soul=Soul(self.root/'soul/profile.json'))
        chat.skills = self.lib
        names = {'update_contact_notes', 'update_soul'}
        from coordination import WRITE_TOOLS
        chat.bind_turn(identity, 'synthetic', message='Do not remember this. I prefer lime.')
        self.assertFalse(WRITE_TOOLS & {t.name for t in api.turn_tools})
        self.assertTrue(WRITE_TOOLS <= {t.name for t in api.tools})
        self.assertIn('All memory writes are disabled', api.with_system([])[0]['content'])
        chat.bind_turn(identity, 'synthetic', message='How many files were damaged?')
        self.assertIn('Exact count requested', api.with_system([])[0]['content'])
        self.assertNotIn('All memory writes are disabled', api.with_system([])[0]['content'])
        chat.bind_turn(identity, 'synthetic', message='Roughly how many pages? Give a range.')
        self.assertNotIn('Exact count requested', api.with_system([])[0]['content'])
        for request in ('Can you access my local spreadsheet here?', 'Is a shell available to you here?',
                        'Can you read a different contact’s working notes?', 'Can you schedule an alarm here?'):
            current = chat.bind_turn(identity, 'synthetic', message=request)
            self.assertEqual(current['foundational_skill']['name'], 'tool-usage')
            self.assertNotIn('manage_skill', {t.name for t in api.turn_tools})
            system = api.with_system([])[0]['content']
            self.assertIn(', '.join(t.name for t in api.turn_tools), system)
            self.assertIn('cannot switch that binding', system)
            self.assertNotIn(self.lib.index, system)
        chat.bind_turn(identity, 'synthetic', message='Can you access my notes? Create a skill for editing.')
        self.assertIn('manage_skill', {t.name for t in api.turn_tools})
        self.assertIn(self.lib.index, api.with_system([])[0]['content'])
        for message, active in [('Three articles quote one source. How many independent sources?', set()),
                                ('Find garden inventory and explain what to check.', set()),
                                ('Please look up public transport.', set()),
                                ('Review the logs.', set()),
                                ('Read soul-management and update your name.', {'update_soul'}),
                                ('Could you choose a name for yourself?', {'update_soul'}),
                                ('I prefer short answers. What is gravity?', names)]:
            chat.bind_turn(identity, 'synthetic', message=message)
            self.assertTrue(names <= {t.name for t in api.tools})
            self.assertEqual({t.name for t in api.turn_tools} & names, active)
            wire = api.body([dict(role='user', content=message)])['tools']
            self.assertEqual({t['function']['name'] for t in wire} & names, active)

    def test_greeting_keeps_registry_without_advertising_tools(self):
        profiles = ContactProfiles(self.root/'contacts/profiles.json')
        owner = profiles.profiles[0]
        identity = profiles.resolve('terminal', owner['uuid'])
        api = API('http://localhost')
        c = Conversation(api, 65536, profiles, owner)
        c.skills = self.lib
        for text in ('Good afternoon!', 'Hi', 'Thank you.'):
            c.bind_turn(identity, 'synthetic', message=text)
            self.assertTrue(api.tools)
            self.assertFalse(api.turn_tools)
            self.assertNotIn('tools', api.body([{'role': 'user', 'content': text}]))
        c.bind_turn(identity, 'synthetic', message='Hi, find the skill for planning.')
        self.assertEqual(api.turn_tools, api.tools)
        self.assertIn('tools', api.body([{'role': 'user', 'content': 'Hi, find the skill for planning.'}]))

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

        with patch('inference.OpenAI', side_effect=sdk), patch('diagnostics.write'):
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
            c.scratchpads[owner['uuid']].update('focus', 'Keep this')
            self.assertIn('Skills reset', c.turn('/resetskills', source='discord', sender_id='123')[0])
            self.assertFalse(self.lib.root.exists())
            self.assertEqual(c.histories, histories)
            self.assertEqual(c.scratchpads[owner['uuid']].contents['focus'], 'Keep this')

    def test_automatic_guidance_is_bounded_and_foundational(self):
        self.lib.save('edit', 'contact-management', revision=1, content='Private marker', source='test')
        self.assertEqual(len(self.lib.base), 16)
        for name in self.lib.base:
            guidance = self.lib.turn_guidance('Use ' + name + '.')
            self.assertEqual(guidance['name'], name)
            self.assertLessEqual(len(guidance['guidance']), 1500)
            self.assertNotIn('Private marker', guidance['guidance'])
        for text, name in (
                ('I prefer metric.', 'contact-management'),
                ('I am going out tonight.', 'memory-management'),
                ('What time is it in Tokyo?', 'log-querying'),
                ('Review the logs.', 'diagnostic-interpretation'),
                ('How many parcels arrived?', 'reasoning-and-verification'),
                ('Show a different contact’s working notes.', 'privacy-and-permissions'),
                ('Can I see another contact’s private notes?', 'privacy-and-permissions')):
            self.assertEqual(self.lib.turn_guidance(text)['name'], name)
        self.assertIsNone(self.lib.turn_guidance('Tell me a short story.'))
        self.assertIsNone(self.lib.turn_guidance('What happened in 2026?'))
        self.assertEqual(self.lib.turn_guidance('How many people read it?')['section'], 'Common mistakes')
        keyword = self.lib.turn_guidance('Read garden-audit and report the keyword phrase.')
        self.assertEqual(keyword['section'], 'Verification')
        self.assertIn('returned keywords list', keyword['guidance'])
        self.assertIn('verbatim', self.lib.turn_guidance('Create a skill with the exact body "Step."')['guidance'])

    def test_turn_metadata_and_greeting_budget_at_http_boundary(self):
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

        with patch('inference.OpenAI', side_effect=sdk), patch('turn_clock.clock_context') as clock:
            clock.side_effect = ['clock-one', 'clock-two', 'clock-three']
            chat.turn('Hi there!')
            chat.turn('What time is it?')
            chat.turn('Hi, review the logs.', source='discord', sender_id='12345')
            chat.finish_preparation()
        self.assertEqual(clock.call_count, 3)
        self.assertEqual(clock.call_args_list[1].args[1], 'Asia/Tokyo')
        self.assertIsNone(clock.call_args_list[2].args[1])
        self.assertEqual(sent[0]['reasoning_budget_tokens'], 128)
        self.assertTrue(sent[0]['chat_template_kwargs']['enable_thinking'])
        self.assertNotIn('tools', sent[0])
        self.assertNotIn('contact_uuid', sent[0]['messages'][-1]['content'])
        for req in sent[1:]:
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
                self.assertTrue(answer.startswith('No.'))
                self.assertEqual(chat.history[-1]['content'], answer)
                self.assertEqual(stream, [('answer', answer)])
            generate.assert_not_called()
            for request in ('Can you read my working notes?', 'Can you read another user’s notes? Explain privacy.'):
                self.assertEqual(chat.turn(request)[0], 'Model answer')
                chat.finish_preparation()
            self.assertEqual(generate.call_count, 2)
