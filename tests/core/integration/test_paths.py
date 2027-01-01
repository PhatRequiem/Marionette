"""Checkout paths, process isolation and independent operator entry points."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.checkout import ROOT
from marionette import paths


class PathTests(unittest.TestCase):
    def test_overrides_are_read_on_use_and_empty_values_match_the_launchers(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(paths.data_dir(), ROOT / 'data')
            self.assertEqual(paths.log_dir(), ROOT / 'data/conversations')
            self.assertEqual(paths.datasheet_path(), ROOT / 'data/setup-datasheet.md')
            with tempfile.TemporaryDirectory() as directory:
                base = Path(directory)
                os.environ['MARIONETTE_DATA_DIR'] = str(base / 'test data')
                self.assertEqual(paths.log_dir(), base / 'test data/conversations')
                self.assertEqual(paths.datasheet_path(), base / 'test data/setup-datasheet.md')
                os.environ['MARIONETTE_LOG_DIR'] = str(base / 'logs')
                os.environ['MARIONETTE_SETUP_DATASHEET_PATH'] = str(base / 'report.md')
                self.assertEqual(paths.log_dir(), base / 'logs')
                self.assertEqual(paths.datasheet_path(), base / 'report.md')
                self.assertFalse(list(base.iterdir()))
            for variable in ('MARIONETTE_DATA_DIR', 'MARIONETTE_LOG_DIR', 'MARIONETTE_SETUP_DATASHEET_PATH'):
                os.environ[variable] = ''
            self.assertEqual(paths.log_dir(), ROOT / 'data/conversations')
            self.assertEqual(paths.datasheet_path(), ROOT / 'data/setup-datasheet.md')

    def test_operator_commands_need_only_the_standard_library(self):
        with tempfile.TemporaryDirectory() as directory:
            # Disable site packages and run outside the checkout, as a separate operator would.
            for script in ('storage.py', 'log_query.py', 'log_snapshot.py'):
                with self.subTest(script=script):
                    result = subprocess.run(
                        [sys.executable, '-E', '-S', '-B', paths.PACKAGE / script, '--help'],
                        cwd=directory, env={'HOME': directory}, capture_output=True, text=True, timeout=5,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('usage:', result.stdout)
            self.assertFalse(list(Path(directory).iterdir()))
