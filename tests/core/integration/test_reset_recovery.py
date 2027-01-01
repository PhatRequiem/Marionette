"""Exercise reset interruption and restart in a disposable launcher checkout."""
from contextlib import closing
import json
import os
import signal
import subprocess
import unittest

from tests.fixtures.launcher import LauncherFixture
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.persistence.storage import open_read


class ResetRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = LauncherFixture(self)
        self.fixture.env.pop('MARIONETTE_LOG_DIR')
        self.data = self.fixture.root / 'data'
        self.database = self.data / 'conversations/marionette.sqlite3'
        self.marker = self.data / '.memory-reset.json'
        self.registry = self.data / 'contacts/profiles.json'
        profiles = ContactProfiles(self.registry)
        owner = profiles.profiles[0]
        self.owner_id = owner['uuid']
        owner.update(name='OLD_OWNER', preferred_name='OLD_ALIAS', timezone='UTC', details='OLD_DETAILS',
                     linked_accounts=[{'service': 'discord', 'account_id': '123', 'alias': 'OLD_LINK'}])
        profiles.add('OLD_GUEST')
        self.notes = ContactNotes(self.data / 'contact_notes')
        self.notes.save(self.owner_id, '# OLD_OWNER\n§\nOLD_NOTE', expected=None)
        self.soul = Soul(self.data / 'soul/profile.json')
        initial = self.soul.read()
        self.soul_id = initial['uuid']
        self.soul.save('OLD_DESCRIPTION', initial['revisions'][-1], name='OLD_NAME')

    def interrupted_launch(self):
        # Change only the fixture's copy and restore it before the recovery launch.
        module = self.fixture.root / 'src/marionette/memory/soul.py'
        original = module.read_text()
        method = '    def write(self, state, *, staging=None):\n'
        self.assertIn(method, original)
        fault = self.fixture.root / 'write-interrupted'
        module.write_text(original.replace(method, method + (
            "        if state['revisions'][-1]['source'] == 'memory reset':\n"
            f"            Path({str(fault)!r}).touch()\n"
            "            raise OSError('Synthetic soul write failure')\n"
        ), 1))
        try:
            with subprocess.Popen(['bash', str(self.fixture.launcher)], cwd='/tmp', env=self.fixture.env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  start_new_session=True, text=True) as process:
                try:
                    # Keep stdin open. Only the interrupted reset should end this session.
                    process.stdin.write('1\nOLD_MESSAGE\n/resetmemory\nOLD_QUEUED_LINE\n')
                    process.stdin.flush()
                    process.wait(timeout=20)
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGTERM)
                        process.communicate(timeout=10)
                output = process.stdout.read()
        finally:
            module.write_text(original)
        self.assertTrue(fault.is_file(), output)
        return output

    def test_restart_finishes_interrupted_reset_before_profile_selection(self):
        output = self.interrupted_launch()
        self.assertIn('Memory reset interrupted', output)
        self.assertNotIn('Memory reset. Soul', output)
        self.assertEqual(output.count('Synthetic reply.'), 1, output)
        self.assertNotIn('OLD_', self.marker.read_text())
        self.assertEqual(self.soul.read()['revisions'][-1]['content'], 'OLD_DESCRIPTION')
        with closing(open_read(self.database)) as db:
            self.assertTrue(db.execute('SELECT generation FROM memory_epoch').fetchone()[0])
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone()[0], 0)

        # A new, unrelated file must block launch before a fresh session starts.
        conflict = self.registry.with_name('PRIVATE_FILE.txt')
        conflict.write_text('keep')
        receipt = self.marker.read_bytes()
        blocked = self.fixture.run_chat()
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn('Memory reset recovery blocked', blocked.stderr)
        self.assertIn('contacts/', blocked.stderr)
        self.assertNotIn(conflict.name, blocked.stderr)
        self.assertNotIn('Who is chatting?', blocked.stdout)
        self.assertEqual(self.marker.read_bytes(), receipt)
        self.assertEqual(conflict.read_text(), 'keep')
        with closing(open_read(self.database)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0], 1)
        conflict.rename(self.fixture.root / 'moved-outside')

        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Who is chatting?', result.stdout)
        self.assertRegex(result.stdout.partition('Who is chatting?')[0] + result.stderr, r'(?i)completed|recovered')
        self.assertNotIn('OLD_', result.stdout)
        self.assertIn('1. Phat', result.stdout)
        self.assertFalse(self.marker.exists())
        registry = json.loads(self.registry.read_text())
        self.assertEqual(registry['owner_uuid'], self.owner_id)
        owner, = registry['profiles']
        self.assertEqual(owner['uuid'], self.owner_id)
        self.assertEqual(owner['name'], 'Phat')
        self.assertIsNone(owner['preferred_name'])
        self.assertIsNone(owner['timezone'])
        self.assertNotIn('details', owner)
        self.assertEqual(owner['linked_accounts'], [{'service': 'discord', 'account_id': '123'}])
        soul = self.soul.read()
        self.assertEqual(soul['uuid'], self.soul_id)
        revision, = soul['revisions']
        self.assertEqual((revision['name'], revision['content']), ('', ''))
        # The first fresh message creates the owner's heading again.
        self.assertEqual(self.notes.read(self.owner_id), '# Phat\n')
        with closing(open_read(self.database)) as db:
            inputs = db.execute("SELECT content FROM messages WHERE kind='input'")
            self.assertEqual([row[0] for row in inputs], ['hello'])
            self.assertFalse(any(b'OLD_' in row[0] for row in db.execute('SELECT raw FROM events')))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_unknown_file_refuses_reset_before_mutation_and_chat_continues(self):
        unrelated = self.data / 'contacts/keep.txt'
        unrelated.write_text('unrelated')
        before = self.registry.read_bytes(), self.soul.read(), self.notes.read(self.owner_id)
        result = subprocess.run(['bash', str(self.fixture.launcher)], cwd='/tmp', env=self.fixture.env,
                                input='1\nOLD_MESSAGE\n/resetmemory\nstill here\n/exit\n',
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Memory reset. Soul', result.stdout)
        self.assertIn('Memory reset refused. Inspect contacts/', result.stdout)
        self.assertNotIn(unrelated.name, result.stdout)
        self.assertFalse(self.marker.exists())
        self.assertEqual(unrelated.read_text(), 'unrelated')
        self.assertEqual((self.registry.read_bytes(), self.soul.read(), self.notes.read(self.owner_id)), before)
        with closing(open_read(self.database)) as db:
            self.assertEqual(db.execute('SELECT generation FROM memory_epoch').fetchone()[0], '')
            inputs = db.execute("SELECT content FROM messages WHERE kind='input' ORDER BY id")
            self.assertEqual([row[0] for row in inputs], ['OLD_MESSAGE', 'still here'])
