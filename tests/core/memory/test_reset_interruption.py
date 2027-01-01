"""Failure boundaries for owner resets, using only disposable application data."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory import reset_recovery
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.persistence.database import Store
from marionette.skills.library import SkillLibrary


class ResetInterruptionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marker = self.root/reset_recovery.PENDING
        self.db = self.root/'conversations/marionette.sqlite3'
        self.store = self.enterContext(closing(Store(self.db)))
        self.session = self.store.start()
        self.descriptor = self.root/'session/log-session.json'
        self.descriptor.parent.mkdir()
        self.descriptor.write_text(json.dumps({'database': str(self.db), 'session': self.session}))
        self.profiles = ContactProfiles(self.root/'contacts/profiles.json')
        self.owner = self.profiles.profiles[0]
        self.owner['custom'] = 'SYNTHETIC_OWNER'
        self.profiles.save()
        self.notes = ContactNotes(self.root/'contact_notes')
        self.note = self.notes.path(self.owner['uuid'])
        self.notes.save(self.owner['uuid'], '# Phat\nSYNTHETIC_NOTE', expected=None)
        self.soul = Soul(self.root/'soul/profile.json')
        self.soul.save('SYNTHETIC_SOUL', self.soul.read()['revisions'][-1], name='Old')
        self.api = Mock(closing=threading.Event(), tools=())
        self.chat = Conversation(self.api, 8192, self.profiles, self.owner, self.notes,
                                 self.store, self.session, self.soul)
        self.chat.skills = SkillLibrary(self.root)
        self.chat.skills.save('create', 'private-example', source='test',
                              content='SYNTHETIC_SKILL', description='Demo')
        self.private = self.root/'skills/learned/private-example/SKILL.md'
        self.store.event(self.session, 'terminal', b'SYNTHETIC_HISTORY')
        with self.store.db:
            self.store.db.execute("INSERT INTO scratchpads VALUES ('contact', ?, 'focus', 'SYNTHETIC_PAD', "
                                  "'2027-01-01T00:00:00+00:00', ?, 'terminal:example')",
                                  (self.owner['uuid'], self.session))
        self.enterContext(patch('marionette.logs.diagnostics.log'))

    def interrupt(self, command='/resetmemory'):
        with self.assertRaisesRegex(RuntimeError, 'Memory reset interrupted'):
            self.chat.turn(command)
        self.assertTrue(self.chat.resetting)
        self.assertTrue(self.chat.shutdown_requested)
        self.assertNotIn('SYNTHETIC', self.marker.read_text())
        with self.assertRaises(RuntimeError):
            self.chat.turn('must not run')
        self.api.reply.assert_not_called()

    def recover(self):
        self.store.close()
        reset_recovery.recover(self.root, self.db)

    def test_sqlite_failure_retains_originals_even_on_restart(self):
        before = [path.read_bytes() for path in (self.profiles.path, self.soul.path, self.note, self.private)]
        # Fail inside the real transaction, after the DELETE statements.
        self.store.db.execute("""CREATE TEMP TRIGGER interrupt_reset BEFORE UPDATE ON memory_epoch
                                 BEGIN SELECT RAISE(ABORT, 'synthetic transaction failure'); END""")
        self.interrupt('/resetall')
        self.assertEqual(self.store.db.execute('SELECT raw FROM events').fetchone()[0], b'SYNTHETIC_HISTORY')
        self.assertEqual(self.store.db.execute('SELECT content FROM scratchpads').fetchone()[0], 'SYNTHETIC_PAD')
        self.assertEqual(self.store.db.execute('SELECT generation FROM memory_epoch').fetchone()[0], '')
        self.recover()
        self.assertFalse(self.marker.exists())
        self.assertEqual(before, [p.read_bytes() for p in (self.profiles.path, self.soul.path, self.note, self.private)])

    def test_memory_only_restart_preserves_skills_and_rejects_replaced_targets(self):
        private = self.private.read_bytes()
        with patch.object(self.profiles, 'save', side_effect=OSError('write failed')):
            self.interrupt()
        self.note.write_text('# Phat\nDifferent note')
        with self.assertRaises(ValueError):
            self.recover()
        self.assertTrue(self.marker.exists())
        self.assertIn('Different note', self.note.read_text())
        self.assertIn('custom', json.loads(self.profiles.path.read_text())['profiles'][0])
        # Simulate an operator moving the conflicting file to safety.
        self.note.rename(self.root/'unrelated.md')
        self.recover()
        self.assertFalse(self.marker.exists())
        self.assertEqual(private, self.private.read_bytes())
        self.assertNotIn('custom', json.loads(self.profiles.path.read_text())['profiles'][0])
        self.assertEqual(self.soul.current_name, '')

    def test_combined_reset_resumes_after_partial_skill_removal(self):
        original = Path.rmdir
        def fail_before_removing_folder(path):
            if path == self.private.parent:
                raise OSError('simulated interruption')
            original(path)
        with patch.object(Path, 'rmdir', fail_before_removing_folder):
            self.interrupt('/resetall')
        self.assertFalse(self.private.exists())
        self.assertTrue(self.private.parent.is_dir())
        self.assertFalse(self.note.exists())
        self.recover()
        self.assertFalse((self.root/'skills').exists())
        self.assertFalse(self.marker.exists())

    def test_unexpected_skill_blocks_combined_reset_before_sqlite_or_files(self):
        with patch('marionette.paths.mount_points', return_value={self.private.parent}):
            with self.assertRaises(ValueError):
                self.chat.turn('/resetall')
        bad = self.private.with_name('other.txt')
        bad.write_text('Keep me')
        with self.assertRaises(ValueError):
            self.chat.turn('/resetall')
        self.api.prepare.assert_not_called()
        self.assertFalse(self.marker.exists() or self.chat.resetting)
        self.assertTrue(self.note.exists() and self.private.exists() and bad.exists())
        self.assertEqual(self.store.generation, '')

    def test_modified_receipt_cannot_widen_scope_or_fake_uncommitted_reset(self):
        with patch.object(self.profiles, 'save', side_effect=OSError):
            self.interrupt()
        original = json.loads(self.marker.read_text())
        for change in ({'skills': True}, {'previous': self.store.generation}):
            self.marker.write_text(json.dumps(original | change))
            with self.assertRaises(ValueError):
                self.recover()
            self.assertTrue(self.private.is_file() and self.note.is_file() and self.marker.is_file())

    def test_restart_after_recorder_failure_requires_matching_identity_and_database(self):
        with patch('marionette.memory.memory_reset._cross_boundary', side_effect=OSError):
            self.interrupt()
        with self.assertRaises(ValueError):
            reset_recovery.recover(self.root, self.root/'other.sqlite3')
        self.assertFalse((self.root/'other.sqlite3').exists())
        clean = self.soul.path.read_bytes()
        self.soul.path.unlink()
        with self.assertRaises(ValueError):
            self.recover()
        self.assertFalse(self.soul.path.exists())
        self.soul.path.write_bytes(clean)
        self.recover()
        self.assertFalse(self.marker.exists())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT * FROM scratchpads').fetchall(), [])
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
