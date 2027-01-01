"""Check durable messages and active history across model and command turns."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.memory.contacts import ContactProfiles
from marionette.model.inference import API
from marionette.persistence.storage import Store, open_read


class TurnLifecycleTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('marionette.logs.diagnostics.log'))
        profiles = ContactProfiles(root / 'contacts/profiles.json')
        self.database = root / 'conversations/test.sqlite3'
        store = self.enterContext(closing(Store(self.database)))
        self.api = API('http://127.0.0.1:1')
        self.api.count = lambda messages: 45 * len(messages)
        self.api.prepare = Mock()
        self.api.reply = Mock(return_value=('Done.', 'stop'))
        self.chat = Conversation(self.api, 512, profiles, profiles.profiles[0],
                                 store=store, session_id=store.start())
        self.addCleanup(self.chat.finish_preparation)
        self.dm = dict(source='discord', sender_id='123')

    def messages(self, identifier):
        # A separate reader sees only committed rows.
        with closing(open_read(self.database)) as db:
            return [tuple(row) for row in db.execute(
                'SELECT conversation_id,kind,content,status FROM messages WHERE message_id=? ORDER BY id',
                (identifier,))]

    def assert_idle(self):
        self.assertFalse(self.chat.lock.locked())
        self.assertFalse(self.chat.generation_lock.locked())
        self.assertEqual(self.chat.cancel(), 'No generation is running.')
        self.assertIsNone(self.chat.pending)
        self.assertIsNone(self.chat.pending_key)

    def test_interrupted_stream_keeps_input_and_reasoning_without_committing_trimmed_history(self):
        self.chat.turn('Keep this exchange.', **self.dm)
        self.chat.finish_preparation()
        original = self.chat.history.copy()
        self.api.count = lambda messages: 100 * len(messages)
        received = ('discord:123', 'input', 'Try again.', 'received')

        def interrupted(messages, reserve, *, on_delta):
            self.assertEqual(len(messages), 1)  # The new input displaced the prior pair.
            self.assertEqual(self.messages('discord:41'), [received])
            on_delta('reasoning', 'First ')
            on_delta('reasoning', 'part.')
            on_delta('answer', 'Partial text')
            raise OSError('stream stopped')

        self.api.reply.side_effect = interrupted
        with self.assertRaisesRegex(OSError, 'stream stopped'):
            self.chat.turn('Try again.', message_id='discord:41', **self.dm)
        self.assertEqual(self.messages('discord:41'), [
            received, ('discord:123', 'reasoning', 'First part.', 'interrupted')])
        self.assertEqual(self.chat.history, original)
        self.assert_idle()

    def test_cancellation_wins_even_if_the_model_returns_an_answer(self):
        def late_reply(messages, reserve, *, on_delta):
            on_delta('reasoning', 'Still working.')
            self.assertIn('Cancellation requested', self.chat.cancel())
            return 'Too late.', 'stop'

        self.api.reply.side_effect = late_reply
        _, finish = self.chat.turn('First.', message_id='discord:42', **self.dm)
        self.assertEqual(finish, 'cancelled')
        self.assertEqual(self.messages('discord:42'), [
            ('discord:123', 'input', 'First.', 'received'),
            ('discord:123', 'reasoning', 'Still working.', 'cancelled')])
        self.assertEqual(self.chat.history, [])
        self.assert_idle()

        self.api.reply.side_effect = None
        self.assertEqual(self.chat.turn('Next.', message_id='discord:43', **self.dm), ('Done.', 'stop'))
        self.assertEqual(self.chat.pending_key, 'discord:123')
        self.assertEqual(self.messages('discord:43'), [
            ('discord:123', 'input', 'Next.', 'received'),
            ('discord:123', 'answer', 'Done.', 'stop')])

    def test_context_switch_commits_preparation_to_previous_sender_without_saving_command(self):
        terminal = self.chat.key
        history_at_guest_count = []
        count = self.api.count

        def observe_count(messages):
            if self.chat.key == 'discord:123':
                history_at_guest_count.append(self.chat.histories[terminal].copy())
            return count(messages)

        self.api.count = observe_count
        self.chat.turn('Oldest exchange.')
        self.chat.turn('Keep this pair.')
        # Five messages including the probe exceed the preparation budget. Three fit.
        retained = self.chat.history[-2:]
        answer, _ = self.chat.turn('/context', message_id='discord:44', **self.dm)
        self.assertIn('45 / 512', answer)
        self.api.prepare.assert_called_once_with(retained)
        self.assertEqual(history_at_guest_count, [retained])
        self.assertEqual(self.chat.histories[terminal], retained)
        self.assertEqual(self.chat.history, [])
        self.assertEqual(self.messages('discord:44'), [])
        self.assertEqual(self.api.reply.call_count, 2)
        self.assert_idle()

    def test_denied_shutdown_and_permitted_clear_have_different_durable_records(self):
        self.chat.turn('Earlier message.', message_id='discord:45', **self.dm)
        denied, _ = self.chat.turn('/shutdown', message_id='discord:46', **self.dm)
        self.assertEqual(denied, 'Access Denied')
        self.assertEqual(self.messages('discord:46'), [])
        self.assert_idle()
        notice, _ = self.chat.turn('/clear', message_id='discord:47', **self.dm)
        self.assertEqual(self.messages('discord:47'), [
            ('discord:123', 'input', '/clear', 'received'),
            ('discord:123', 'notice', notice, 'stop')])
        self.assertEqual(len(self.messages('discord:45')), 2)
        self.assertEqual(self.chat.history, [])
        self.api.reply.assert_called_once()
        self.assert_idle()
