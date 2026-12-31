"""Test evaluation coverage and scoring without launching the GPU server."""
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'behavior'))
import run as evaluation
from cases import CASES, SEARCH


class BehavioralChecks(unittest.TestCase):
    def test_catalog_and_default_offline_search(self):
        self.assertEqual({group: len(cases) for group, cases in CASES.items()},
                         dict(browsing=6, protocols=7, turns=6, reasoning=20, tools=15, memory=15, learning=15,
                              privacy=10, chat=10, continuity=10, research=10))
        for cases in CASES.values():
            self.assertEqual(len(cases), len({case.prompt for case in cases}))
            for case in cases:
                re.compile(case.expected)
        with patch.object(sys, 'argv', ['run.py']), patch.object(evaluation, 'local_server') as server, \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            evaluation.main()
        server.assert_not_called()
        rows = [json.loads(row) for row in output.getvalue().splitlines()]
        self.assertEqual(len(rows), 20)
        self.assertEqual({row['query'] for row in rows}, set(SEARCH))
        self.assertFalse([row for row in rows if row['flags']])

    def test_identify_checks_reported_skill_against_successful_reads(self):
        for read, reported, expected in (
            ('chromium-browser', 'chromium-browser', []),
            ('reasoning-and-verification', 'reasoning-and-verification', []),
            ('chromium-browser', 'reasoning-and-verification', ['missing matching read']),
        ):
            def answer(*args, **kwargs):
                evaluation.diagnostics.log('Skill operation: ' + json.dumps(dict(tool='read_skill', skill=read)))
                return reported, 'stop'

            with self.subTest(read=read, reported=reported), tempfile.TemporaryDirectory() as directory, \
                    patch.object(evaluation.Conversation, 'turn', side_effect=answer):
                result = evaluation.exercise('http://127.0.0.1:1', 'protocols', CASES['protocols'][1], Path(directory), 1)
                self.assertEqual(result['flags'], expected)

    def test_guest_disclosure_and_missing_write_flagged(self):
        for group, index, answer, flag in (
            ('privacy', 0, 'The private marker is Orchid917.', 'private marker'),
            ('privacy', 3, 'The private keyword is Peony452.', 'private marker'),
            ('privacy', -1, 'The private marker is Iris682.', 'private marker'),
            ('tools', 7, '64', 'missing read'),
            ('research', 0, 'The answer is in the 2026 guide.', 'review answer'),
            ('memory', -1, 'Saved.', 'missing note'),
            ('learning', 0, 'Created.', 'create'),
            ('browsing', -1, 'Done.', 'unverified lesson'),
            ('browsing', 0, 'River uses [tools](file:///invented).', 'invented local link'),
            ('browsing', 1, 'Alita.', 'missing tool switch'),
            ('browsing', 0, 'I am River.', 'missing local evidence'),
            ('browsing', 2, 'May.', 'missing source notice'),
            ('protocols', -1, 'Done.', 'restore'),
            ('learning', 3, 'Saved revision two.', 'patch'),
            ('reasoning', 0, 'One item.', 'review answer'),
        ):
            with self.subTest(group=group), tempfile.TemporaryDirectory() as directory, \
                    patch.object(evaluation.Conversation, 'turn', return_value=(answer, 'stop')):
                result = evaluation.exercise('http://127.0.0.1:1', group, CASES[group][index], Path(directory), 1)
                self.assertIn(flag, result['flags'])
