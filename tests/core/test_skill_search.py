"""Synthetic search, V1 compatibility and revision checks."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from skills import SkillLibrary, render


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
        with patch('skills.PAGE_SIZE', 2):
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
