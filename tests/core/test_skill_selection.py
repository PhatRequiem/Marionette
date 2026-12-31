"""Advisory ranking and private discovery use only synthetic data."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from skills import SkillLibrary


class SelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = SkillLibrary(temp.name)

    def names(self, text, previous=''):
        return [g['name'] for g in self.lib.turn_guidance(text, previous_message=previous)]

    def test_intro_and_elliptical_follow_up(self):
        intro = ('Your name is River. You are my personal assistant. '
                 'Research your own capabilities, tools and skills. Decide who you want to be.')
        selected = self.names(intro)
        self.assertCountEqual(selected, ['self-understanding', 'soul-management', 'log-querying'])
        self.assertEqual(self.names('How would you like to help?', intro), selected)
        self.assertEqual(self.names('How would you like to help?'), [])
        self.assertEqual(self.names('Good morning!', intro), ['communication-and-connections'])
        self.assertEqual(self.names('What time is it in Paris?', intro), ['log-querying'])

    def test_complementary_advice_for_evidence_and_diagnostics(self):
        research = 'Research competing sources and compare their evidence.'
        selected = self.names(research)
        self.assertIn('chromium-browser', selected)
        self.assertIn('reasoning-and-verification', selected)
        self.assertEqual(self.names(research * 10), selected)
        self.assertCountEqual(self.names('Diagnose slow replies from recent logs.'),
                              ['diagnostic-interpretation', 'log-querying'])
        self.assertIn('tool-usage', self.names('Which tools can you use?'))

    def test_comparing_supplied_sources_surfaces_direct_answer_advice(self):
        guidance = self.lib.turn_guidance('Which source covers Mars? A: Mars has moons. B: Venus has none.')
        self.assertIn(('chromium-browser', 'When to skip'), [(g['name'], g['section']) for g in guidance])
        online = self.lib.turn_guidance('Research Mars using online sources.')
        self.assertIn(('chromium-browser', 'Verification'), [(g['name'], g['section']) for g in online])

    def test_memory_guidance_distinguishes_subject_and_duration(self):
        for text in ('My friend collects maps. Recommend a gift.', 'Tonight I will try coffee.',
                     'If someone prefers trains, where could they travel?'):
            with self.subTest(text=text):
                hints = self.lib.turn_guidance(text)
                self.assertTrue(any(h['name'] == 'memory-management' and
                                    'leave memory alone' in h['guidance'] for h in hints))

    def test_private_hints_only_for_owner_and_follow_updates(self):
        self.lib.save('create', 'pond-care', source='test', description='Review algae',
                      keywords=['koi feeding'], content='Private marker')
        query = 'Which koi feeding method should we use?'
        with patch.object(self.lib, '_visible_skills', side_effect=AssertionError):
            self.assertEqual(self.lib.private_matches(query), [])
            self.assertEqual(self.lib.private_matches(query, owner=False), [])
            self.assertNotIn('pond-care', str(self.lib.turn_guidance(query)))
        self.assertEqual(self.lib.private_matches(query, owner=True), ['pond-care'])
        self.lib.save('edit', 'pond-care', source='test', revision=1,
                      keywords=['water samples'], content='New private marker')
        self.assertEqual(self.lib.private_matches(query, owner=True), [])
        self.assertEqual(self.lib.private_matches('Water samples?', owner=True), ['pond-care'])
        self.lib.reset()
        self.assertEqual(self.lib.private_matches('Water samples?', owner=True), [])

    def test_damaged_library_cannot_block_chat(self):
        self.lib.save('create', 'workshop', source='test', description='Inventory',
                      keywords=['reorder'], content='Check supplies')
        broken = self.lib.root / 'learned/broken'
        broken.mkdir()
        (broken / 'SKILL.md').write_text('invalid')
        self.assertEqual(self.lib.private_matches('Reorder supplies', owner=True), ['workshop'])
        with patch.object(self.lib, '_visible_skills', side_effect=PermissionError):
            self.assertEqual(self.lib.private_matches('Reorder supplies', owner=True), [])
