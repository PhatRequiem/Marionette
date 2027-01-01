"""Operator controls use synthetic state and never touch real profiles."""
import io
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.checkout import ROOT
from marionette.chat.conversation import Conversation
from marionette.interfaces.discord_access import DiscordAccess
from marionette.memory.contacts import ContactProfiles


class OperatorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.profiles = ContactProfiles(self.root / 'contacts/profiles.json')
        self.owner = self.profiles.profiles[0]
        self.owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        self.profiles.save()
        self.api = Mock(closing=threading.Event(), cancelled=threading.Event(), tools=())
        self.api.address = 'http://127.0.0.1:1'
        self.api.count.return_value = 100
        self.c = Conversation(self.api, 8192, self.profiles, self.owner)
        self.c.discord_access = DiscordAccess(self.root)
        self.c.discord_control = SimpleNamespace(data=self.root, address='synthetic', database=self.root/'db')
        self.logs = patch('marionette.logs.diagnostics.log').start()
        self.addCleanup(patch.stopall)

    def test_status_connections_context_and_permissions_without_generation(self):
        self.api.opener.open.return_value = io.BytesIO(b'{"status":"ok"}')
        with patch('marionette.interfaces.operator_status.probe', return_value={'discord':'online'}):
            self.assertIn('Model: online', self.c.turn('/status')[0])
            self.assertIn('Discord: online', self.c.turn('/connections')[0])
        self.assertIn('100 / 8192', self.c.turn('/context')[0])
        self.assertIn('3995', self.c.turn('/context')[0])
        self.c.terminal_profile = self.profiles.add('Guest')
        for command in ('status', 'connections', 'cancel'):
            self.assertEqual(self.c.turn('/'+command)[0], 'Access Denied')
        self.assertIn('100 / 8192', self.c.turn('/context')[0])
        self.api.reply.assert_not_called()
        self.assertIsNone(self.c.pending)

    def test_dm_rules_persist_override_general_access_and_protect_owner(self):
        self.c.turn('/ddm off')
        self.assertIn('allowed', self.c.turn('/ddm allow <@456>')[0])
        self.assertTrue(DiscordAccess(self.root).admits('456'))
        self.assertFalse(self.c.discord_access.admits('789'))
        self.c.turn('/ddm block 456')
        self.c.turn('/ddm on')
        self.assertFalse(self.c.discord_access.admits('456'))
        self.c.turn('/ddm allow 456')
        self.assertTrue(self.c.discord_access.admits('456'))
        self.assertIn('stays open', self.c.turn('/ddm block 123')[0])
        for value in ('name', '<@123', '123>', '0', str(2**64)):
            self.assertIn('Usage:', self.c.turn('/ddm allow '+value)[0])

    def test_cancel_bypasses_turn_queue_preserves_history_and_can_resume(self):
        entered = threading.Event()
        self.api.cancel_reply.side_effect = self.api.cancelled.set
        def reply(*args, **kwargs):
            entered.set()
            self.assertTrue(self.api.cancelled.wait(3))
            raise RuntimeError('interrupted')
        self.api.reply.side_effect = reply
        original = [{'role':'user','content':'existing'}]
        self.c.history = original.copy()
        result = []
        thread = threading.Thread(target=lambda: result.append(self.c.turn('new input')))
        thread.start()
        self.assertTrue(entered.wait(2))
        self.assertEqual(self.c.cancel('discord', '456'), 'Access Denied')
        stale, _ = self.c.submit_discord('/cancel', sender_id='123', generation='stale')
        self.assertIn('discarded', stale)
        self.assertFalse(self.api.cancelled.is_set())
        answer, _ = self.c.submit_discord('/cancel', sender_id='123')
        self.assertIn('Cancellation requested', answer)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result[0][1], 'cancelled')
        self.assertEqual(self.c.history, original)
        self.assertIsNone(self.c.pending)
        self.assertFalse(self.api.closing.is_set())
        self.assertEqual(self.c.cancel(), 'No generation is running.')
        self.api.reply.side_effect = lambda *a, **k: ('next answer', 'stop')
        self.assertEqual(self.c.turn('next')[0], 'next answer')
        self.c.finish_preparation()
        self.assertFalse(self.api.cancelled.is_set())

    def test_terminal_reads_cancel_during_turn_and_keeps_other_input(self):
        import os
        from marionette.interfaces.terminal import CancelInput
        reader, writer = os.pipe()
        cancelled = threading.Event()
        control = Mock()
        control.cancel.side_effect = lambda: (cancelled.set() or 'Cancellation requested')
        try:
            with os.fdopen(reader) as stream, patch('sys.stdin', stream), patch.object(stream, 'isatty', return_value=True), patch('sys.stdout', io.StringIO()):
                inputs = CancelInput()
                with inputs.watch(control):
                    os.write(writer, b'next message\n/cancel\n')
                    self.assertEqual(inputs.deferred.get(timeout=2), 'next message')
                    self.assertTrue(cancelled.wait(2))
                control.cancel.assert_called_once_with()
        finally:
            os.close(writer)

    def test_deferred_lines_cannot_cross_reset_or_profile_change(self):
        from marionette.interfaces.terminal import CancelInput
        inputs = CancelInput()
        with patch('sys.stdin.isatty', return_value=False):
            inputs.sync(self.c)
            inputs.deferred.put('stale private line')
            inputs.sync(self.c)
            self.assertEqual(inputs.deferred.qsize(), 1)
            self.c.epoch = 'fresh'
            inputs.sync(self.c)
            self.assertTrue(inputs.deferred.empty())
            inputs.deferred.put('/shutdown')
            self.c.terminal_profile = None
            inputs.sync(self.c)
            self.assertTrue(inputs.deferred.empty())

    def test_removed_profile_requires_explicit_reselection(self):
        from marionette.interfaces import terminal
        self.c.terminal_profile = None
        with patch('builtins.input', side_effect=['/shutdown', '', '1', '/exit']), \
             patch('sys.stdout', io.StringIO()):
            terminal.run(self.c)
        self.assertEqual(self.c.terminal_profile, self.owner)
        self.assertFalse(self.c.shutdown_requested)
        self.api.reply.assert_not_called()

    def test_context_rebinds_owner_tools_and_current_soul_without_creating_notes(self):
        from marionette.memory.contact_notes import ContactNotes
        from marionette.memory.soul import Soul
        from marionette.skills.library import SkillLibrary
        self.c.contact_notes = ContactNotes(self.root/'contact_notes')
        self.c.skills = SkillLibrary(self.root)
        self.c.soul = Soul(self.root/'soul/profile.json')
        schemas = []
        def count(history):
            self.assertEqual(history, [{'role': 'user', 'content': ''}])
            schemas.append({t.name for t in self.api.tools})
            return len(schemas[-1]) * 10
        self.api.count.side_effect = count
        self.c.turn('/context')
        self.c.soul.save('new name description', self.c.soul.read()['revisions'][-1], name='')
        self.c.turn('/context', source='discord', sender_id='456')
        self.assertEqual(self.api.system_prompt, 'new name description')
        self.c.turn('/context', source='discord', sender_id='123')
        self.assertEqual(schemas[0], schemas[2])
        self.assertEqual(schemas[0] - schemas[1], {'update_soul', 'manage_skill'})
        self.assertIn('update_contact_notes', schemas[1])
        self.assertFalse((self.root/'contact_notes').exists())
        self.api.reply.assert_not_called()

    def test_interactive_terminal_cancel_then_queued_exit(self):
        import os
        import select
        import subprocess
        import time
        script = '''
import sys, threading
from pathlib import Path
from unittest.mock import Mock
from marionette.memory.contacts import ContactProfiles
from marionette.chat.conversation import Conversation
from marionette.interfaces.terminal import run
profiles = ContactProfiles(Path(sys.argv[1]) / 'contacts/profiles.json')
api = Mock(closing=threading.Event(), cancelled=threading.Event(), tools=())
api.count.return_value = 100
api.cancel_reply.side_effect = api.cancelled.set
def reply(*args, **kwargs):
    print('GENERATION_STARTED', flush=True)
    if not api.cancelled.wait(5): raise RuntimeError('cancel timed out')
    raise RuntimeError('cancelled')
api.reply.side_effect = reply
run(Conversation(api, 8192, profiles, profiles.profiles[0]))
'''
        master, slave = os.openpty()
        process = subprocess.Popen([sys.executable, '-c', script, str(self.root)], cwd=ROOT / 'src',
            stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        output = b''
        try:
            os.write(master, b'hello\n')
            deadline = time.monotonic() + 5
            while b'GENERATION_STARTED' not in output and time.monotonic() < deadline:
                if select.select([master], [], [], .1)[0]: output += os.read(master, 65536)
            self.assertIn(b'GENERATION_STARTED', output)
            os.write(master, b'/cancel\n/exit\n')
            deadline = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < deadline:
                if select.select([master], [], [], .1)[0]:
                    try: output += os.read(master, 65536)
                    except OSError: break
            self.assertEqual(process.wait(timeout=2), 0, output.decode())
            self.assertIn(b'Generation cancelled.', output)
            self.assertNotIn(b'cancel timed out', output)
        finally:
            if process.poll() is None:
                process.kill(); process.wait()
            os.close(master)
