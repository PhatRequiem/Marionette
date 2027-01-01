"""Command routing and clearing preserve existing interface behavior."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import tests.checkout
from marionette.chat.commands import HELP_TEXT, render_help, execute_clear, recognize


class CommandTests(unittest.TestCase):
    def test_interface_specific_recognition(self):
        for source in ('terminal', 'discord'):
            self.assertEqual(recognize(' /help \n', source), 'help')
            self.assertEqual(recognize(' /clear \n', source), 'clear')
            self.assertEqual(recognize(' /shutdown \n', source), 'shutdown')
            self.assertIsNone(recognize('hello', source))
        self.assertEqual(recognize(' /exit ', 'terminal'), 'exit')
        self.assertEqual(recognize('/unknown', 'terminal'), 'help')
        self.assertIsNone(recognize('/exit', 'discord'))
        self.assertIsNone(recognize('/unknown', 'discord'))
        self.assertIsNone(recognize(' /unknown', 'terminal'))

    def test_whitespace_argument_boundaries_and_unknown_command_fallback(self):
        for message, terminal, discord in (
            ('\t/context \n', 'context', 'context'),
            ('  /refreshsetup\t', 'refreshsetup', None),
            ('\n/ddm\tallow  123 ', 'ddm', 'ddm'),
            ('/ddm off extra', 'ddm', 'ddm'),
            ('/ddmoff', 'help', None),
            ('/clear now', 'help', None),
            (' /clear now', None, None),
            ('/cancel\nplease', 'help', None),
            ('/resetmemory 123', 'help', None),
            ('/refreshsetup force', 'help', None),
            ('/CLEAR', 'help', None),
            ('\t \n', None, None),
        ):
            with self.subTest(message=message):
                self.assertEqual(recognize(message, 'terminal'), terminal)
                self.assertEqual(recognize(message, 'discord'), discord)

    def test_discord_controls_terminal_owner_only_without_model(self):
        import tempfile
        import threading
        from marionette.memory.contacts import ContactProfiles
        from marionette.chat.conversation import Conversation
        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles=ContactProfiles(Path(directory)/'profiles.json')
            owner=profiles.profiles[0];guest=profiles.add('Guest')
            for command in ('startdiscord','stopdiscord'):
                self.assertEqual(recognize('/'+command,'terminal'),command)
                self.assertIsNone(recognize('/'+command,'discord'))
                for selected in (owner,guest):
                    api=Mock(closing=threading.Event())
                    convo=Conversation(api,8192,profiles,selected)
                    convo.discord_control=Mock()
                    convo.setup_refresh = Mock()
                    method=convo.discord_control.start if command=='startdiscord' else convo.discord_control.stop
                    method.return_value='synthetic result'
                    answer,finish=convo.turn('/'+command)
                    if selected is owner:
                        method.assert_called_once_with()
                        self.assertEqual(answer,'synthetic result')
                    else:
                        method.assert_not_called()
                        self.assertEqual(answer,'Access Denied')
                    convo.setup_refresh.assert_called_once_with(reason='command' if selected is owner else None)
                    api.reply.assert_not_called()
                    self.assertIsNone(convo.pending)

    def test_clear_waits_only_after_authorization_and_does_not_run_model(self):
        history = [{'role': 'user', 'content': 'retain until cleared'}]
        finish = Mock()
        conversation = SimpleNamespace(key='discord:123', history=history,
                                       finish_preparation=finish)
        with patch('marionette.logs.diagnostics.log'):
            self.assertIn('Permission denied', execute_clear(conversation,
                {'contact_uuid': 'guest', 'source': 'discord', 'sender_id': '456'}))
            finish.assert_not_called()
            self.assertIs(conversation.history, history)
            self.assertEqual(execute_clear(conversation,
                {'contact_uuid': 'owner', 'source': 'discord', 'sender_id': '123'}), 'Chat history cleared.')
        finish.assert_called_once_with()
        self.assertEqual(conversation.history, [])

    def test_shutdown_requires_saved_owner_and_never_calls_model(self):
        import tempfile
        import threading
        from marionette.memory.contacts import ContactProfiles
        from marionette.chat.conversation import Conversation
        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles = ContactProfiles(Path(directory) / 'profiles.json')
            owner = profiles.profiles[0]
            owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
            profiles.save()
            guest = profiles.add('Guest')
            for source, sender, selected, allowed in (
                ('terminal', None, guest, False), ('discord', '456', owner, False),
                ('terminal', None, owner, True), ('discord', '123', guest, True)):
                api = Mock(closing=threading.Event())
                conversation = Conversation(api, 8192, profiles, selected)
                answer, finish = conversation.turn('/shutdown', source=source, sender_id=sender)
                self.assertEqual(conversation.shutdown_requested, allowed)
                self.assertEqual(finish, 'shutdown' if allowed else 'stop')
                if not allowed: self.assertEqual(answer, 'Access Denied')
                api.reply.assert_not_called()
                self.assertIsNone(conversation.pending)
                self.assertFalse(api.closing.is_set())  # UI returns through normal cleanup.

    def test_manual_setup_refresh_is_owner_terminal_only_and_never_generates(self):
        import tempfile
        import threading
        from marionette.memory.contacts import ContactProfiles
        from marionette.chat.conversation import Conversation
        self.assertEqual(recognize('/refreshsetup','terminal'),'refreshsetup')
        self.assertIsNone(recognize('/refreshsetup','discord'))
        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles=ContactProfiles(Path(directory)/'profiles.json')
            owner=profiles.profiles[0];guest=profiles.add('Guest')
            for selected in (owner,guest):
                api=Mock(closing=threading.Event())
                convo=Conversation(api,8192,profiles,selected)
                convo.setup_refresh=Mock(return_value='updated')
                answer,_=convo.turn('/refreshsetup')
                forced = [call(force=True)] if selected is owner else []
                self.assertEqual(convo.setup_refresh.call_args_list, forced + [call(reason=None)])
                self.assertEqual(answer,'Setup datasheet: updated' if selected is owner else 'Access Denied')
                api.reply.assert_not_called();self.assertIsNone(convo.pending)

    def test_ddm_refreshes_for_reports_and_changes_but_only_valid_changes_write_policy(self):
        import tempfile
        import threading
        from marionette.chat.conversation import Conversation
        from marionette.interfaces.discord_access import DiscordAccess
        from marionette.memory.contacts import ContactProfiles

        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles = ContactProfiles(Path(directory) / 'profiles.json')
            api = Mock(closing=threading.Event())
            convo = Conversation(api, 8192, profiles, profiles.profiles[0])
            convo.discord_access = DiscordAccess(directory)
            guest = dict(source='discord', sender_id='456')
            for command, sender, expected, reason, writes in (
                ('/ddm', {}, 'ON', 'command', False),
                ('/ddm off extra', {}, 'Usage:', 'command', False),
                ('/ddm allow 123 extra', {}, 'Usage:', 'command', False),
                ('/ddm off', guest, 'Access Denied', None, False),
                (' /ddm\toff  ', {}, 'OFF', 'command', True),
            ):
                with self.subTest(command=command):
                    convo.setup_refresh = Mock()
                    self.assertIn(expected, convo.turn(command, **sender)[0])
                    convo.setup_refresh.assert_called_once_with(reason=reason)
                    self.assertEqual(convo.discord_access.path.exists(), writes)
            self.assertFalse(DiscordAccess(directory).enabled())
            api.reply.assert_not_called()

    def test_memory_reset_commands_refresh_setup_only_for_authorized_owners(self):
        import tempfile
        import threading
        from marionette.chat.conversation import Conversation
        from marionette.memory.contacts import ContactProfiles

        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'), \
                patch('marionette.memory.memory_reset.reset_memory', return_value='Synthetic reset'):
            profiles = ContactProfiles(Path(directory) / 'profiles.json')
            owner, guest = profiles.profiles[0], profiles.add('Guest')
            for selected in (owner, guest):
                for command in ('/resetmemory', '/resetall', '/resetskills'):
                    with self.subTest(command=command, owner=selected is owner):
                        convo = Conversation(Mock(closing=threading.Event()), 8192, profiles, selected)
                        convo.skills = Mock()
                        convo.setup_refresh = Mock()
                        convo.turn(command)
                        reason = 'command' if selected is owner and command != '/resetskills' else None
                        convo.setup_refresh.assert_called_once_with(reason=reason)

    def test_help_is_available_without_owner_and_preserves_history_without_model(self):
        import threading
        from marionette.chat.conversation import Conversation
        for source in ('terminal', 'discord'):
            api = Mock(closing=threading.Event())
            conversation = Conversation(api, 8192)
            conversation.history = [{'role': 'user', 'content': 'retain context'}]
            before = conversation.history.copy()
            answer, finish = conversation.turn(' /help ', source=source, sender_id='123')
            self.assertEqual((answer, finish), (render_help(source), 'stop'))
            self.assertEqual(conversation.history, before)
            self.assertIsNone(conversation.pending)
            api.reply.assert_not_called()
            api.count.assert_not_called()
        commands = ('help', 'ddm [on|off]', 'clear', 'resetmemory', 'resetskills', 'resetall', 'shutdown', 'startdiscord',
                    'stopdiscord', 'refreshsetup', 'exit', 'status', 'connections', 'context', 'cancel',
                    'ddm allow <user>', 'ddm block <user>')
        self.assertEqual(len(HELP_TEXT.splitlines()), len(commands) + 1)
        for command in commands:
            self.assertIn('/' + command + ' — ', HELP_TEXT)

    def test_ddm_owner_policy_persists_and_blocks_queued_nonowner_before_registration(self):
        import tempfile
        import threading
        from marionette.memory.contacts import ContactProfiles
        from marionette.chat.conversation import Conversation
        from marionette.interfaces.discord_access import DiscordAccess
        with tempfile.TemporaryDirectory() as directory, patch('marionette.logs.diagnostics.log'):
            profiles = ContactProfiles(Path(directory) / 'profiles.json')
            owner = profiles.profiles[0]
            owner['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
            profiles.save()
            guest = profiles.add('Guest')
            api = Mock(closing=threading.Event())
            convo = Conversation(api, 8192, profiles, owner)
            convo.discord_access = DiscordAccess(directory)
            self.assertTrue(convo.discord_access.enabled())
            self.assertIn('OFF', convo.turn('/ddm off')[0])
            self.assertFalse(DiscordAccess(directory).enabled())
            self.assertEqual(convo.discord_access.path.stat().st_mode & 0o777, 0o600)
            before = len(profiles.profiles)
            self.assertIn('access denied', convo.turn('private input', source='discord', sender_id='456')[0])
            self.assertEqual(len(profiles.profiles), before)
            self.assertIn('OFF', convo.turn('/ddm', source='discord', sender_id='123')[0])
            self.assertIn('ON', convo.turn('/ddm on', source='discord', sender_id='123')[0])
            self.assertIn('Usage:', convo.turn('/ddm maybe')[0])
            self.assertTrue(convo.discord_access.enabled())
            convo.terminal_profile = guest
            self.assertEqual(convo.turn('/ddm off')[0], 'Access Denied')
            self.assertEqual(convo.turn('/ddm off', source='discord', sender_id='456')[0], 'Access Denied')
            self.assertTrue(convo.discord_access.enabled())
            convo.discord_access.path.write_text('invalid')
            self.assertFalse(convo.discord_access.enabled())
            self.assertIn('ON', convo.turn('/ddm on', source='discord', sender_id='123')[0])
            api.reply.assert_not_called()
            self.assertIsNone(convo.pending)

    def test_help_colors_terminal_only_and_filters_terminal_commands_for_discord(self):
        import re
        from marionette.interfaces.style import COLORS
        text = render_help('terminal', colored=True)
        self.assertIn(COLORS['meta'] + '/help', text)
        self.assertIn(COLORS['warning'] + ' (owner only)', text)
        self.assertEqual(re.sub(r'\x1b\[[0-9;]*m', '', text), HELP_TEXT)
        self.assertEqual(render_help('terminal'), HELP_TEXT)
        discord = render_help('discord', colored=True)
        self.assertNotIn('\x1b', discord)
        for name in ('/startdiscord', '/stopdiscord', '/refreshsetup', '/exit'):
            self.assertNotIn(name, discord)
        self.assertIn('/status', discord)
        self.assertIn('/help', discord)
