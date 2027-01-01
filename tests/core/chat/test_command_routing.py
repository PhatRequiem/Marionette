"""Check that input, dispatch, help and rendering use the same command definition."""
from concurrent.futures import Future
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch

import tests.checkout
from marionette.chat import commands
from marionette.chat.conversation import Conversation, QueuedDM
from marionette.interfaces import terminal
from marionette.memory.contacts import ContactProfiles


class CommandRoutingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('marionette.logs.diagnostics.log'))
        self.enterContext(patch('sys.stdin.isatty', return_value=False))
        self.output = self.enterContext(patch('sys.stdout', new_callable=io.StringIO))
        self.parse = self.enterContext(patch.object(commands, 'parse', wraps=commands.parse))
        profiles = ContactProfiles(root / 'contacts/profiles.json')
        self.owner = profiles.profiles[0]
        self.owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        profiles.save()
        self.api = Mock(closing=threading.Event(), tools=())
        self.chat = Conversation(self.api, 8192, profiles, self.owner)
        self.addCleanup(self.chat.finish_preparation)

    def discord(self, text, sender='123'):
        # Let the terminal drain the real queue synchronously. Threaded handoff
        # and timeout behavior are covered in test_connection.
        put = self.chat.incoming.put

        def display(queued):
            put(queued)
            self.assertTrue(terminal.display_discord(self.chat))

        with patch.object(self.chat.incoming, 'put', side_effect=display):
            return self.chat.submit_discord(text, sender_id=sender)

    def test_one_definition_handles_both_interfaces_and_checks_the_saved_owner(self):
        handler = Mock(return_value=('Synthetic notice.', 'stop'))
        command = commands.Command(handler, 'Show a synthetic notice.', owner_only=True, arguments='<value>')
        with patch.dict(commands.COMMANDS, synthetic=command):
            for source in ('terminal', 'discord'):
                self.assertIn('/synthetic <value> — Show a synthetic notice. (owner only)',
                              commands.render_help(source))
            with patch('builtins.input', side_effect=['/synthetic one', '/exit']):
                terminal.run(self.chat)
            self.assertEqual(self.discord('/synthetic two'), ('Synthetic notice.', 'stop'))
            self.assertEqual(self.discord('/synthetic three', sender='456'), ('Access Denied', 'stop'))

        self.assertEqual(self.output.getvalue().count('Synthetic notice.'), 2)
        self.assertEqual([c.args[0].message.args for c in handler.call_args_list], [('one',), ('two',)])
        self.assertEqual(self.parse.call_args_list, [
            call('/synthetic one', 'terminal'), call('/exit', 'terminal'),
            call('/synthetic two', 'discord'), call('/synthetic three', 'discord')])
        self.api.reply.assert_not_called()
        self.assertIsNone(self.chat.pending)

    def test_terminal_help_and_discord_chat_for_same_unknown_command(self):
        self.api.count.return_value = 20
        self.api.reply.return_value = ('Synthetic answer.', 'stop')
        with patch('builtins.input', side_effect=['/unknown', '/exit']):
            terminal.run(self.chat)
        self.assertIn('Available commands:', self.output.getvalue())
        self.api.reply.assert_not_called()
        self.assertEqual(self.discord('/unknown'), ('Synthetic answer.', 'stop'))
        self.assertEqual(self.parse.call_args_list, [
            call('/unknown', 'terminal'), call('/exit', 'terminal'), call('/unknown', 'discord')])
        self.api.reply.assert_called_once()
        self.assertTrue(self.chat.history[0]['content'].endswith('/unknown'))
        self.assertEqual(self.chat.pending_key, 'discord:123')

    def test_external_loop_restores_terminal_prompt_after_discord_reply(self):
        def reply(messages, reserve, *, on_delta):
            on_delta('reasoning', 'Private reasoning')
            on_delta('answer', 'Visible answer')
            return 'Visible answer', 'length'

        self.api.count.return_value = 20
        self.api.reply.side_effect = reply
        future = Future()
        self.chat.incoming.put(QueuedDM(message=commands.parse('Hello', 'discord'), sender_id='456',
                                        epoch=self.chat.epoch, future=future))
        with patch('select.select', return_value=([True], [], [])), patch('builtins.input', return_value='/exit'):
            terminal.run(self.chat, external=True)
        self.assertEqual(future.result(timeout=1), ('Visible answer', 'length'))
        prompt = f"[Terminal · {self.owner['uuid']}]\n> "
        self.assertEqual(self.output.getvalue(), (
            f'\n{prompt}\n\n[Discord · 456]\nHello\n\nAnswer:\nVisible answer\n'
            f'[Reasoning and answer reached their shared token allowance.]\n\n\n{prompt}'
        ))
