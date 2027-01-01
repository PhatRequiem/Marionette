"""Synthetic search, V1 compatibility and revision checks."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tests.checkout
from marionette.skills.library import SkillLibrary, render


class SkillSearchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.foundations = self.data / 'foundations'
        self.foundation('verify')
        self.library = SkillLibrary(self.data, self.foundations)

    def foundation(self, name, description='Check', keywords=None):
        path = self.foundations / name / 'SKILL.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        header = f'name: "{name}"\ndescription: "{description}"\n'
        if keywords is not None:
            header += f'keywords: {json.dumps(keywords)}\n'
        path.write_text(f'---\n{header}---\n\nCheck this.\n')

    def names(self, query, **options):
        return [item['name'] for item in self.library.listing(query=query, **options)['skills']]

    def test_rank_before_pagination_and_require_all_words(self):
        self.foundation('aa', keywords=['verifying'])
        self.foundation('bb', description='Verify results')
        self.foundation('cc-verify')
        self.foundation('dd', keywords=['verify', 'quality control'])
        self.foundation('ee', keywords=['verify'])
        self.library = SkillLibrary(self.data, self.foundations)
        self.assertEqual(self.names('  VERIFY '), ['verify', 'dd', 'ee', 'cc-verify', 'bb', 'aa'])
        self.assertEqual(self.names('CONTROL check'), ['dd'])
        self.assertEqual(self.names('quality   control'), ['dd'])
        self.assertEqual(self.names('results quality'), [])
        self.assertEqual(self.names(''), ['aa', 'bb', 'cc-verify', 'dd', 'ee', 'verify'])
        with patch('marionette.skills.library.PAGE_SIZE', 2):
            self.assertEqual(self.names('verify'), ['verify', 'dd'])
            self.assertEqual(self.names('verify', page=2), ['ee', 'cc-verify'])
            self.assertEqual(self.library.listing(query='verify', page=2)['next_page'], 3)
            self.assertIsNone(self.library.listing(query='verify', page=3)['next_page'])

    def test_legacy_fingerprint_and_private_aliases(self):
        base = self.library.read('verify')
        legacy = ('---\nname: "verify"\ndescription: "Check"\nmetadata: '
                  + json.dumps(base['metadata']) + '\n---\n\nCheck this.\n')
        self.assertEqual(render(base), legacy)
        self.assertEqual(self.library.fingerprint('verify'), hashlib.sha256(legacy.encode()).hexdigest())
        self.library.save('edit', 'verify', source='test', revision=1, content=base['content'],
                          keywords=['Second   opinion'])
        self.library = SkillLibrary(self.data, self.foundations)
        self.assertFalse(self.library.read('verify', owner=True).get('base_changed'))
        self.assertEqual(self.names('second opinion', owner=True), ['verify'])
        self.assertEqual(self.names('second opinion'), [])
        self.assertNotIn('Second opinion', self.library.index)
        self.library.restore('verify', 1)
        self.assertEqual(self.names('second opinion', owner=True), [])
        self.library.restore('verify', 2)
        self.assertEqual(self.library.read('verify', owner=True)['keywords'], ['Second opinion'])

    def test_keywords_survive_patch_and_clear_on_request(self):
        result = self.library.save('create', 'demo', source='test', description='Review',
                                   content='Review this.', keywords=['reviewing'])
        self.assertTrue(result['changed'])
        self.library.save('patch', 'demo', source='test', revision=1, old_text='this', new_text='twice')
        self.assertEqual(self.names('reviewing', owner=True), ['demo'])
        self.library.save('edit', 'demo', source='test', revision=2, content='Review twice.', keywords=[])
        self.assertEqual(self.names('reviewing', owner=True), [])

    def test_no_op_preserves_revision_and_does_not_create_an_override(self):
        for action, args in [('edit', dict(content=' Check this. ')),
                             ('patch', dict(old_text='this', new_text='this'))]:
            self.assertEqual(self.library.save(action, 'verify', source='test', revision=1, **args),
                             dict(name='verify', changed=False, revision=1))
        self.assertFalse(self.library.root.exists())
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.library.save('edit', 'verify', source='test', revision=2, content='Check this.')

    def test_full_size_body_round_trips_with_keywords(self):
        content = 'a' * 6000
        self.library.save('create', 'demo', source='test', description='Review',
                          content=content, keywords=['reviewing'])
        self.assertEqual(self.library.read('demo', owner=True)['content'], content)

    def test_invalid_keywords_rejected_on_disk_and_before_writes(self):
        for values in ('word', [''], [3], ['two', ' TWO '], ['a\nb'], ['a'*41], list(map(str, range(11)))):
            with self.subTest(values=values):
                self.foundation('bad', keywords=values)
                with self.assertRaises(ValueError):
                    SkillLibrary(self.data, self.foundations)
                with self.assertRaises(ValueError):
                    self.library.save('create', 'demo', source='test', description='Demo',
                                      content='Check this.', keywords=values)
        self.assertFalse(self.library.root.exists())

    def test_v11_natural_queries_find_expected_foundations_in_top_three(self):
        cases = {
            'chromium-browser': ('research', 'web research', 'source evaluation'),
            'reasoning-and-verification': ('fact checking', 'fact-checking', 'check facts', 'verify claims',
                                           'conflicting sources', 'uncertainty', 'critically evaluate'),
            'problem-solving': ('decision making', 'decision-making', 'compare options'),
            'scratchpad-management': ('planning', 'plan a task', 'scratchpad', 'scratch pad'),
            'context-management': ('resume work',),
            'communication-and-connections': ('active listening', 'emotional support'),
            'self-reflection-and-learning': ('fix a mistake', 'learn from feedback', 'feedback',
                                             'learn from mistakes', 'learning from mistakes'),
            'contact-management': ('remember my preference',),
            'diagnostic-interpretation': ('troubleshoot', 'why did discord fail'),
            'memory-management': ('memory reset', 'reset memory'),
            'skill-management': ('skill editing',),
        }
        self.library = SkillLibrary(self.data)
        for expected, queries in cases.items():
            for query in queries:
                with self.subTest(query=query):
                    self.assertIn(expected, self.names(query)[:3])

    def test_only_fallback_when_full_match_missing(self):
        self.foundation('garden', keywords=['drainage', 'pots'])
        self.foundation('partial', keywords=['drainage'])
        self.library = SkillLibrary(self.data, self.foundations)
        query = 'How do I check pot drainage, please?'
        self.assertEqual(self.names(query), ['garden'])
        self.assertNotIn('partial_match', self.library.listing(query=query))
        self.assertTrue(self.library.listing(query=query + ' outdoors')['partial_match'])
        self.assertEqual(self.names(query + ' outdoors'), ['garden'])
        self.assertEqual(self.names('pot unknown'), [])
        self.assertEqual(self.names('...'), [])

    def test_whitespace_duplicates_and_visible_overlap_hints(self):
        from marionette.skills.tools import ListSkills
        create = dict(action='create', name='garden', description='Review', source='test',
                      content='Count pots. Check drainage.')
        self.library.save(**create)
        with self.assertRaisesRegex(ValueError, 'Duplicate blocked'):
            self.library.save(**(create | dict(name='copy', content='Count    pots.\nCheck drainage.')))
        proposed = 'Check the pot count and inspect drainage.'
        with patch('marionette.logs.diagnostics.log') as log:
            owner = ListSkills(self.library, True, 'test')
            guest = ListSkills(self.library, False, 'test')
            args = dict(compare_content=proposed)
            self.assertEqual(json.loads(owner.call(args))['possible_overlaps'], ['garden'])
            self.assertNotIn('possible_overlaps', json.loads(guest.call(args)))
            self.assertNotIn(proposed, str(log.call_args_list))
            self.assertFalse(json.loads(owner.call(dict(compare_content='z'*6001)))['success'])
        result = self.library.save(**(create | dict(name='review', content=proposed)))
        self.assertTrue(result['changed'])
        self.assertEqual(result['possible_overlaps'], ['garden'])

    def test_damaged_private_skills_isolated_without_disclosure_or_reset(self):
        from marionette.skills.tools import ListSkills
        self.library.save('create', 'broken', description='Private', content='Private', source='test')
        self.library.save('edit', 'verify', content='Private', revision=1, source='test')
        broken = self.library.root / 'learned/broken/SKILL.md'
        override = self.library.root / 'overrides/verify/SKILL.md'
        broken.write_text('synthetic damage')
        override.write_text('---\nname: "verify"\nmetadata: ' + '[' * 2000 + '\n---\nsecret')
        result = self.library.save('create', 'working', description='Review', content='Working', source='test')
        self.assertIn('broken', result['warning'])
        self.assertEqual(self.names('', owner=True), ['working'])
        self.assertEqual(self.names(''), ['verify'])
        self.assertNotIn('warning', self.library.listing())
        with patch('marionette.logs.diagnostics.log') as log:
            listing = json.loads(ListSkills(self.library, True, 'test').call({}))
            self.assertIn('verify', listing['warning'])
            self.assertIn('warning', str(log.call_args))
            self.assertNotIn('synthetic damage', str(log.call_args))
        for name in ('broken', 'verify'):
            with self.assertRaises(ValueError):
                self.library.read(name, owner=True)
            with self.assertRaises(ValueError):
                self.library.save('edit', name, revision=1, source='test', content='Replacement')
        with self.assertRaises(ValueError):
            self.library.reset()
        self.assertEqual(broken.read_text(), 'synthetic damage')
        self.assertEqual(self.library.read('working', owner=True)['content'], 'Working')
