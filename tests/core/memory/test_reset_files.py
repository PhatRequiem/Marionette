"""Only verified application entries can enter a memory reset plan."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid

import tests.checkout
from marionette import paths
from marionette.memory.contacts import ContactProfiles
from marionette.memory.reset_files import memory_files
from marionette.memory.soul import Soul
from marionette.persistence.backup import backup, export_sql
from marionette.persistence.database import Store, open_read


class ResetFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'data'
        self.contacts = self.root / 'contacts/profiles.json'
        self.soul = self.root / 'soul/profile.json'
        self.database = self.root / 'conversations/marionette.sqlite3'
        self.descriptor = self.root / 'session/log-session.json'
        self.notes = self.root / 'contact_notes'
        self.notes.mkdir(parents=True)
        self.contacts.parent.mkdir()
        self.uid = 'aaaaaaaa-1111-4000-8000-000000000001'
        self.contacts.write_text(json.dumps({
            'version': 1, 'owner_uuid': self.uid,
            'profiles': [{'uuid': self.uid, 'name': 'Synthetic', 'discord_id': '123'}],
        }))
        ContactProfiles(self.contacts)
        self.legacy = self.contacts.with_name('profiles.v1.backup.json')
        Soul(self.soul)
        self.store = self.enterContext(closing(Store(self.database)))
        self.session = self.store.start()
        self.descriptor.parent.mkdir()
        self.descriptor.write_text(json.dumps({'session': self.session, 'database': str(self.database)}))

    def assert_refused(self, *, live=True):
        with self.assertRaises(ValueError) as error:
            memory_files(self.root, self.database, live=live)
        self.assertNotIn(str(self.root), str(error.exception))
        self.assertNotIn('SECRET', str(error.exception))

    def test_recognizes_notes_backups_and_exports_without_writing(self):
        current = self.notes / f'{self.uid}.md'
        current.write_text('# Synthetic\n§\nOne\n§\nTwo')
        old = self.notes / f'{uuid.uuid4()}.md'
        old.write_text('# Previous\nOld format\n\nAnother paragraph')
        export = self.soul.with_name('export.json')
        export.write_bytes(self.soul.read_bytes())
        self.store.event(self.session, 'terminal', b'synthetic' * 2048)
        database_copy = self.database.with_name('backup.sqlite3')
        backup(self.database, database_copy)
        sql = self.database.with_name('export.sql')
        with closing(open_read(self.database)) as source, sql.open('w') as stream:
            export_sql(source, stream)
        archive = self.database.parent / 'archive'
        archive.mkdir()
        for name in ('skills/private.txt', 'discord/config', 'downloads/model', 'setup-datasheet.md'):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text('preserve')

        def contents():
            return {p: p.read_bytes() if p.is_file() else None for p in self.root.rglob('*')}

        original = contents()
        plan = memory_files(self.root, self.database)
        self.assertCountEqual(plan, [self.legacy, current, old, export, database_copy, sql, archive])
        self.assertEqual(contents(), original)

    def test_session_socket_is_protected_and_recovery_can_lack_descriptor(self):
        address = self.descriptor.with_name('chat.sock')
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(address))
            self.assertEqual(memory_files(self.root, self.database), [self.legacy])
            self.assertTrue(address.is_socket())
        address.unlink()
        address.touch()
        self.assert_refused()
        address.unlink()
        self.descriptor.unlink()
        self.assert_refused()
        self.assertEqual(memory_files(self.root, self.database, live=False), [self.legacy])
        self.descriptor.parent.rmdir()
        self.assertEqual(memory_files(self.root, self.database, live=False), [self.legacy])

    def test_pre_upgrade_copies_are_recognized_without_migration_during_recovery(self):
        self.store.db.execute('DROP TABLE scratchpads')
        self.store.db.execute('PRAGMA user_version=5')
        copy = self.database.with_name('backup.sqlite3')
        backup(self.database, copy)
        sql = self.database.with_name('export.sql')
        with closing(open_read(self.database)) as source, sql.open('w') as stream:
            export_sql(source, stream)
        original = copy.read_bytes(), sql.read_bytes()
        with closing(Store(self.database)) as upgraded:
            self.assertEqual(upgraded.db.execute('PRAGMA user_version').fetchone()[0], 6)
        self.assertCountEqual(memory_files(self.root, self.database, live=False), [copy, sql, self.legacy])
        self.assertEqual((copy.read_bytes(), sql.read_bytes()), original)
        sql.write_bytes(original[1].replace(b'user_version=5;', b'user_version=7;'))
        self.assert_refused()

    def test_backup_table_set_must_match_its_version(self):
        copy = self.database.with_name('backup.sqlite3')
        backup(self.database, copy)
        with closing(sqlite3.connect(copy)) as db:
            db.execute('PRAGMA user_version=5')  # The v6 table is unexpected in this version.
        self.assert_refused()
        with closing(sqlite3.connect(copy)) as db:
            db.execute('PRAGMA user_version=6')
            db.execute('DROP TABLE scratchpads')
        self.assert_refused()

    def test_unknown_files_and_legacy_trees_block_the_whole_plan(self):
        for name in ('contacts/SECRET.json', 'soul/identity.json', 'session/SECRET',
                     'session/log-session.tmp', 'conversations/custom.sqlite3', 'conversations/archive',
                     'conversations/exports/SESSION-model.txt', 'conversations/archive/nested/SECRET',
                     'contact_notes/notes.md', 'identities/profiles.json', 'characters/old.md', 'self/identity.json'):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('SECRET')
                self.assert_refused()
                self.assertEqual(path.read_text(), 'SECRET')
                self.assertTrue(self.legacy.is_file())
                path.unlink()
                while path.parent != self.root and path.parent.name in (
                        'archive', 'exports', 'nested', 'identities', 'characters', 'self'):
                    path = path.parent
                    path.rmdir()

    def test_requires_valid_note_format_and_canonical_filenames(self):
        for name, text in ((self.uid.upper(), '# Test'), (self.uid.replace('-', ''), '# Test'),
                           (self.uid, 'SECRET'), (self.uid, '# '), (self.uid, '# Test\n§\n'),
                           (self.uid, '# Test\x00'), (self.uid, '# Test\n' + 'x' * 1400)):
            with self.subTest(name=name):
                note = self.notes / f'{name}.md'
                note.write_text(text)
                self.assert_refused()
                note.unlink()

    def test_rejects_unrecognized_backups_and_dumps(self):
        fake = self.database.with_name('backup.sqlite3')
        with closing(sqlite3.connect(fake)) as db:
            db.execute('CREATE TABLE unrelated (id INTEGER)')
        self.assert_refused()
        fake.unlink()
        for entry in (fake, self.database.with_name('export.sql'), self.soul.with_name('export.json'),
                      self.legacy):
            with self.subTest(name=entry.name):
                entry.write_text('SECRET')
                self.assert_refused()
                self.assertEqual(entry.read_text(), 'SECRET')
                entry.unlink()
        self.legacy.write_text('{"version":1, "profiles":[]}')
        self.assert_refused()

    def test_exports_must_belong_to_the_active_identities(self):
        export = self.soul.with_name('export.json')
        active = Soul.read_path(self.soul)
        for other in ({'unrelated': 'SECRET'}, active | {'uuid': str(uuid.uuid4())},
                      active | {'revisions': []}):
            export.write_text(json.dumps(other))
            self.assert_refused()
        # A matching schema-1 export must not be upgraded during recognition.
        active['schema_version'] = 1
        del active['revisions'][0]['name']
        old = json.dumps(active)
        export.write_text(old)
        self.assertCountEqual(memory_files(self.root, self.database), [export, self.legacy])
        self.assertEqual(export.read_text(), old)
        self.legacy.write_text(self.legacy.read_text().replace(self.uid, str(uuid.uuid4())))
        self.assert_refused()

    def test_exact_root_active_files_and_database_required(self):
        alias = self.root.parent / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            memory_files(alias, alias / 'conversations/marionette.sqlite3')
        with self.assertRaises(ValueError):
            memory_files(self.root, self.database.with_name('renamed.sqlite3'))
        self.store.close()
        for path in (self.database, self.contacts, self.soul, self.descriptor):
            with self.subTest(name=path.name):
                saved = path.rename(self.root.parent / 'saved')
                self.assert_refused()
                path.mkdir()
                self.assert_refused(live=False)
                path.rmdir()
                saved.rename(path)

    def test_links_mounts_and_special_files_are_rejected_even_in_protected_paths(self):
        other = self.root.parent / 'SECRET'
        other.write_text('preserve')
        with patch.object(Path, 'is_mount', lambda path: path == self.notes):
            self.assert_refused()
        self.store.close()
        for path in (self.database.with_name('marionette.sqlite3-wal'),
                     self.database.with_name('marionette.sqlite3-shm'),
                     self.soul.with_name('export.json')):
            with self.subTest(name=path.name):
                path.symlink_to(other)
                self.assert_refused()
                path.unlink()
                path.hardlink_to(other)
                self.assert_refused()
                path.unlink()
                os.mkfifo(path)
                self.assert_refused()
                path.unlink()
        self.notes.rmdir()
        self.notes.symlink_to(self.root.parent, target_is_directory=True)
        self.assert_refused()
        self.assertEqual(other.read_text(), 'preserve')

    def test_same_device_mounts_block_only_the_affected_tree(self):
        table = b'35 24 8:1 /elsewhere /tmp/some\\040folder/notes rw - ext4 /dev/mock rw\n'
        with patch.object(Path, 'read_bytes', return_value=table):
            self.assertEqual(paths.mount_points(), {Path('/tmp/some folder/notes')})
        with patch('marionette.paths.mount_points', return_value={self.notes}):
            self.assert_refused()
        with patch('marionette.paths.mount_points', return_value={self.legacy}):
            self.assert_refused()
        with patch('marionette.paths.mount_points', return_value={self.root / 'skills'}):
            self.assertEqual(memory_files(self.root, self.database), [self.legacy])
