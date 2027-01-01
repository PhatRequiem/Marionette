"""Synthetic DM checks; never connect to Discord or use private credentials."""
import asyncio
import contextlib
import datetime
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import tests.checkout
from marionette.chat.conversation import Conversation
from marionette.interfaces import discord_bot as bot
from marionette.interfaces import discord_delivery, discord_messages
from marionette.memory.contacts import ContactProfiles
from marionette.persistence import reset_boundary


@contextlib.asynccontextmanager
async def typing():
    yield


def message(number=1, owner=123, guild=None, channel=None, content='hello', attachments=None):
    if channel is None:
        channel = Mock(spec=bot.discord.DMChannel)
        channel.id = 789
        channel.send = AsyncMock(return_value=SimpleNamespace(id=987))
        channel.typing = typing
    return SimpleNamespace(id=number, author=SimpleNamespace(id=owner, bot=False, display_name="Synthetic Discord Name"),
                           guild=guild, channel=channel, content=content,
                           created_at=datetime.datetime.now(datetime.timezone.utc),
                           attachments=attachments or [], stickers=[])


class FakeAPI:
    def __init__(self):
        self.closing = threading.Event()
        self.requests = []
    def count(self, messages):
        return 10
    def reply(self, messages, reserve, *, on_delta):
        assert on_delta is None
        self.requests.append(messages.copy())
        return 'Final answer.', 'stop'


class DMTests(unittest.IsolatedAsyncioTestCase):
    async def test_dm_access_blocks_before_content_and_rechecks_queued_messages(self):
        from marionette.interfaces.discord_access import DiscordAccess
        with tempfile.TemporaryDirectory() as directory:
            self.client.access = DiscordAccess(directory)
            self.client.access.set_enabled(False)
            blocked = message(owner=456)
            await self.client.on_message(blocked)
            self.request.assert_not_called()
            blocked.channel.send.assert_not_called()
            self.events.assert_not_called()
            self.transcript.assert_not_called()
            self.client.access.set_enabled(True)
            await self.client.turn_lock.acquire()
            queued = asyncio.create_task(self.client.on_message(message(number=2, owner=456)))
            await asyncio.sleep(0)
            self.client.access.set_enabled(False)
            self.client.turn_lock.release()
            await queued
            self.request.assert_not_called()
            await self.client.on_message(message(number=3, owner=123))
            self.request.assert_called_once()

    async def test_cancel_reaches_main_chat_while_adapter_turn_lock_is_held(self):
        self.request.side_effect = None
        self.request.return_value = {'answer':'Cancellation requested', 'finish':'stop'}
        incoming = message(owner=123, content='/cancel')
        async with self.client.turn_lock:
            await asyncio.wait_for(self.client.on_message(incoming), 1)
        self.request.assert_awaited_once()
        self.assertEqual(incoming.channel.send.await_args.args[0], 'Cancellation requested')

    async def test_reset_discards_waiting_dm_before_logging_or_advancing_watermark(self):
        incoming = message()
        with patch.object(reset_boundary, 'current_generation', return_value='') as generation:
            async with self.client.turn_lock:
                waiting = asyncio.create_task(self.client.on_message(incoming))
                await asyncio.sleep(0)
                generation.assert_called_once()
                generation.return_value = 'next-generation'
            await waiting
        self.request.assert_not_awaited()
        self.events.assert_not_called()
        self.transcript.assert_not_called()
        self.assertEqual(self.client.last_message_ids, {})
        incoming.channel.send.assert_not_awaited()

    async def test_terminal_reset_during_request_suppresses_stale_answer_and_notice(self):
        incoming = message()
        self.request.side_effect = None
        self.request.return_value = {'answer': 'Previous generation', 'finish': 'length'}
        with patch.object(reset_boundary, 'current_generation', side_effect=['', '', 'next-generation']):
            await self.client.on_message(incoming)
        self.transcript.assert_called_once()
        self.assertEqual(self.transcript.call_args.args[0], 'user')
        self.assertEqual(self.events.call_args.kwargs['outcome'], 'interrupted')
        incoming.channel.send.assert_not_awaited()

    async def asyncSetUp(self):
        self.api = FakeAPI()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        profiles = ContactProfiles(Path(temporary.name) / 'profiles.json')
        profiles.profiles[0]['linked_accounts'] = [{'service': 'discord', 'account_id': '123'}]
        self.conversation = Conversation(self.api, 65536, profiles, profiles.profiles[0])
        async def request(address, text, sender_id, *, message_id=None, generation=None, display_name=None):
            answer, finish = self.conversation.turn(text, source='discord', sender_id=str(sender_id), message_id=message_id, display_name=display_name)
            return {'answer': answer, 'finish': finish, 'timings': {'main_queue_ms': 2, 'processing_ms': 3}}
        self.request = self.enterContext(patch.object(discord_messages, 'request', side_effect=request))
        self.client = bot.DMChat('/synthetic/socket', 123)
        self.client.access = bot.DiscordAccess(temporary.name)
        self.logged = self.enterContext(patch('marionette.logs.diagnostics.log'))
        self.events = self.enterContext(patch.object(discord_delivery, 'log'))
        self.enterContext(patch.object(bot, 'log', self.events))
        self.transcript = self.enterContext(patch.object(discord_delivery, 'transcript'))

    async def test_shutdown_owner_only_and_acknowledged_without_model(self):
        denied = message(owner=456, content='/shutdown')
        await self.client.on_message(denied)
        denied.channel.send.assert_awaited_once()
        self.assertEqual(denied.channel.send.await_args.args, ('Access Denied',))
        self.assertFalse(self.conversation.shutdown_requested)
        allowed = message(number=2, owner=123, content='/shutdown')
        await self.client.on_message(allowed)
        allowed.channel.send.assert_awaited_once()
        self.assertEqual(allowed.channel.send.await_args.args, ('Shutting down Marionette. Saved memory will be kept.',))
        self.assertTrue(self.conversation.shutdown_requested)
        self.assertEqual(self.api.requests, [])

    async def test_new_sender_display_name_is_saved_without_changing_identity(self):
        incoming = message(owner=456)
        await self.client.on_message(incoming)
        identity = self.conversation.profiles.resolve('discord', '456')
        self.assertEqual(identity['display_name'], 'Synthetic Discord Name')
        self.assertEqual(identity['sender_id'], '456')
        incoming = message(number=2, owner=456)
        incoming.author.display_name = 'Later Discord Name'
        await self.client.on_message(incoming)
        self.assertEqual(self.conversation.profiles.resolve('discord', '456'), identity)

    async def test_reset_completion_keeps_transport_watermarks_and_delivers_notice(self):
        token = '00000000-0000-0000-0000-000000000001'
        incoming = message(number=777, content='/resetmemory')
        self.client.last_message_ids[456] = 99
        self.request.side_effect = None
        self.request.return_value = {'answer': 'Memory reset.', 'finish': 'resetmemory'}
        with patch.object(reset_boundary, 'current_generation', side_effect=['', '', token, token]), \
             patch.object(bot.sys, 'stdout', Mock()) as output:
            await self.client.on_message(incoming)
        incoming.channel.send.assert_awaited_once()
        self.assertEqual(incoming.channel.send.call_args.args[0], 'Memory reset.')
        self.assertEqual(self.client.last_message_ids[456], 99)
        self.assertEqual(self.client.last_message_ids[incoming.channel.id], 777)
        output.buffer.write.assert_called_once_with(reset_boundary.marker(token) + b'\n')

    async def test_message_log_id_and_delivery_boundaries(self):
        await self.client.on_message(message(number=7654))
        self.assertEqual(self.request.call_args.kwargs['message_id'], 'discord:7654')
        boundaries = [call for call in self.events.call_args_list if '========== MESSAGE' in call.args[0]]
        self.assertEqual(len(boundaries), 2)
        self.assertIn('MESSAGE START', boundaries[0].args[0])
        self.assertIn('MESSAGE END', boundaries[1].args[0])
        for call in boundaries:
            self.assertEqual(call.kwargs['log_message_id'], 'discord:7654')
        self.assertEqual(boundaries[-1].kwargs['outcome'], 'delivered')

    async def asyncTearDown(self):
        if self.conversation.pending:
            await asyncio.to_thread(self.conversation.pending.result)
        await self.client.close()

    async def test_human_one_to_one_dms_and_no_duplicate_events(self):
        guild = message(guild=object())
        group = message(channel=Mock(spec=bot.discord.GroupChannel))
        automated = message(); automated.author.bot = True
        for item in (guild, group, automated):
            await self.client.on_message(item)
        self.assertEqual(self.api.requests, [])
        self.transcript.assert_not_called()
        accepted = message()
        await self.client.on_message(accepted)
        await self.client.on_message(accepted)
        self.assertEqual(len(self.api.requests), 1)
        self.assertEqual(accepted.channel.send.await_args.args, ('Final answer.',))
        self.assertFalse(accepted.channel.send.await_args.kwargs['allowed_mentions'].everyone)
        self.assertFalse(self.client.intents.message_content)
        self.assertTrue(self.client.intents.dm_messages)

    async def test_other_sender_has_separate_history_and_clears_only_their_dm(self):
        await self.client.on_message(message(number=10, content='owner message'))
        other = message(number=2, owner=456, content='visitor message')
        other.channel.id = 790
        await self.client.on_message(other)
        self.assertEqual(len(self.api.requests), 2)
        metadata = json.loads(self.api.requests[-1][-1]['content'].split('\n', 1)[1].split('\n\nMessage:')[0])
        self.assertNotEqual(metadata['contact_uuid'], self.conversation.profiles.data['owner_uuid'])
        self.assertNotIn('owner message', str(self.api.requests[-1]))
        self.assertEqual(len(self.api.requests[-1]), 1)
        denied = message(number=3, owner=456, channel=other.channel, content='/clear')
        await self.client.on_message(denied)
        self.assertEqual('Chat history cleared.', other.channel.send.await_args.args[0])
        self.assertEqual(len(self.api.requests), 2)
        self.assertEqual(self.conversation.history, [])
        self.assertEqual(len(self.conversation.histories['discord:123']), 2)
        await self.client.on_message(other)
        self.assertEqual(len(self.api.requests), 2)

    async def test_concurrent_dms_stay_in_order_and_clear_discards_history(self):
        first, second = message(content='one'), message(number=2, content='two')
        await asyncio.gather(self.client.on_message(first), self.client.on_message(second))
        self.assertEqual([m['content'].split('\n\nMessage:\n', 1)[-1] for m in self.api.requests[1]], ['one', 'Final answer.', 'two'])
        await self.client.on_message(message(number=3, content='/clear'))
        await self.client.on_message(message(number=4, content='fresh'))
        self.assertEqual(len(self.api.requests[-1]), 1)
        self.assertTrue(self.api.requests[-1][0]['content'].endswith('Message:\nfresh'))

    async def test_attachments_never_reach_model(self):
        await self.client.on_message(message(attachments=[object()]))
        self.assertEqual(self.api.requests, [])

    async def test_empty_answer_is_rejected_but_delivery_failure_keeps_own_history(self):
        with patch.object(self.api, 'reply', return_value=('', 'length')):
            item = message()
            await self.client.on_message(item)
            self.assertEqual(self.conversation.history, [])
            self.assertIn('could not finish', item.channel.send.await_args.args[0])
        item = message(number=2)
        item.channel.send.side_effect = bot.discord.HTTPException(SimpleNamespace(status=500, reason='synthetic'), 'failed')
        await self.client.on_message(item)
        self.assertEqual(self.conversation.history[-1]['content'], 'Final answer.')

    async def test_long_answer_split_without_loss_or_reasoning(self):
        answer = ('line 😀 @everyone\n' * 500)
        item = message()
        with patch.object(self.api, 'reply', return_value=(answer, 'stop')):
            await self.client.on_message(item)
        parts = [call.args[0] for call in item.channel.send.await_args_list]
        self.assertEqual(''.join(parts), answer)
        self.assertTrue(all(len(part.encode('utf-16-le')) // 2 <= 1900 for part in parts))
        self.assertEqual(self.conversation.history[-1]['content'], answer)

    async def test_reset_stops_later_chunks_and_notices(self):
        epoch = ['']
        item = message()
        async def reset_during_send(*args, **kwargs):
            epoch[0] = 'new-generation'
            return SimpleNamespace(id=987)
        item.channel.send.side_effect = reset_during_send
        with patch.object(reset_boundary, 'current_generation', side_effect=lambda _: epoch[0]), \
             patch.object(self.api, 'reply', return_value=('x'*4100, 'length')):
            await self.client.on_message(item)
        item.channel.send.assert_awaited_once()
        self.assertEqual(self.events.call_args.kwargs['outcome'], 'interrupted')

    async def test_length_notice_failure_preserves_delivery(self):
        item = message()
        item.channel.send.side_effect = [SimpleNamespace(id=987), OSError('notice failed')]
        with patch.object(self.api, 'reply', return_value=('answer', 'length')):
            await self.client.on_message(item)
        self.assertEqual(item.channel.send.await_count, 2)
        self.assertEqual(self.events.call_args.kwargs['outcome'], 'delivered')
        self.assertTrue(any(c.args[0] == 'Discord length notice failed.' for c in self.events.call_args_list))

    async def test_fresh_receipt_follows_reset_marker(self):
        token = '00000000-0000-0000-0000-000000000002'
        events = []
        with patch.object(reset_boundary, 'current_generation', return_value=token), \
             patch.object(bot.sys, 'stdout', Mock()) as output:
            output.buffer.write.side_effect = events.append
            self.events.side_effect = lambda text, **kw: events.append(text)
            self.request.side_effect = None
            self.request.return_value = {'answer':'done', 'finish':'stop'}
            await self.client.on_message(message())
        self.assertEqual(events[:2], [reset_boundary.marker(token) + b'\n', 'Discord message received.'])

    async def test_received_metadata_and_timing_breakdown(self):
        item = message()
        item.created_at -= datetime.timedelta(seconds=2)
        with patch.object(bot.DMChat, 'latency', new_callable=PropertyMock, return_value=.025):
            await self.client.on_message(item)
        events = {call.args[0]: call.kwargs for call in self.events.call_args_list}
        received = events['Discord message received.']
        self.assertEqual((received['sender_id'], received['channel_id'], received['message_id']),
                         ('123', '789', '1'))
        self.assertEqual(received['heartbeat_ms'], 25)
        self.assertGreaterEqual(received['receipt_delay_ms'], 2000)
        self.assertEqual(received['created_at'], item.created_at.isoformat())
        self.assertIn('received_at', received)
        self.assertGreaterEqual(events['Discord turn started.']['adapter_queue_ms'], 0)
        local = events['Local response completed.']
        self.assertEqual((local['main_queue_ms'], local['processing_ms']), (2, 3))
        self.assertGreaterEqual(local['local_response_ms'], 0)
        sent = events['Discord chunk sent.']
        self.assertEqual((sent['outgoing_message_id'], sent['chunk'], sent['chunk_count']), ('987', 1, 1))
        self.assertGreaterEqual(sent['send_ms'], 0)
        self.assertGreaterEqual(events['Discord answer delivered.']['total_ms'], 0)

    async def test_partial_send_logs_codes_and_progress_without_error_payload(self):
        item = message()
        error = bot.discord.HTTPException(SimpleNamespace(status=403, reason='Forbidden'),
                                          {'code': 50007, 'message': 'synthetic-secret-payload'})
        item.channel.send.side_effect = [SimpleNamespace(id=987), error, SimpleNamespace(id=988)]
        with patch.object(self.api, 'reply', return_value=('a' * 2000, 'stop')):
            await self.client.on_message(item)
        failure = next(call.kwargs for call in self.events.call_args_list
                       if call.args[0] == 'Discord chunk failed.')
        self.assertEqual((failure['chunk'], failure['chunk_count'], failure['confirmed_chunks']), (2, 2, 1))
        self.assertEqual((failure['http_status'], failure['discord_code']), (403, 50007))
        self.assertNotIn('synthetic-secret-payload', str(self.events.call_args_list))
        self.assertFalse(any(c.args[0] == 'Discord answer delivered.' for c in self.events.call_args_list))

    async def test_connection_events_and_unavailable_latency(self):
        with patch.object(bot.DMChat, 'latency', new_callable=PropertyMock, return_value=float('nan')):
            await self.client.on_connect()
            await self.client.on_disconnect()
            first_disconnect = self.client.disconnected_at
            await self.client.on_disconnect()
            self.assertEqual(self.client.disconnected_at, first_disconnect)
            await self.client.on_resumed()
        resumed = self.events.call_args.kwargs
        self.assertIsNone(resumed['heartbeat_ms'])
        self.assertGreaterEqual(resumed['downtime_ms'], 0)
        self.assertIsNone(self.client.disconnected_at)


class ConfigAndStreamingTests(unittest.TestCase):
    def test_main_chat_shutdown_disconnects_adapter(self):
        closed = []
        class Client:
            def __init__(self, *args):
                self.done = asyncio.Event()
                self.turn_lock = asyncio.Lock()
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            async def start(self, token):
                await self.done.wait()
            async def close(self):
                closed.append(True)
                self.done.set()
        status_server = Mock(wait_closed=AsyncMock())
        address = Mock()
        address.stat.side_effect = [SimpleNamespace(st_ino=123), FileNotFoundError()]
        with patch.object(bot, 'read_config', return_value=(123, 'synthetic')), \
             patch.object(bot, 'ADDRESS', address), patch.object(bot, 'DMChat', Client), \
             patch.object(bot, 'log'), patch.object(bot.sys, 'argv', ['discord_bot.py']), \
             patch.object(bot.asyncio, 'sleep', new_callable=AsyncMock), \
             patch('marionette.interfaces.operator_status.start', new_callable=AsyncMock, return_value=status_server):
            self.assertEqual(bot.main(), 0)
        self.assertEqual(closed, [True])
        status_server.close.assert_called_once()
        status_server.wait_closed.assert_awaited_once()

    def test_config_fails_closed_and_does_not_echo_token(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / '.env'
            p.write_text('DISCORD_ALLOWED_USER_ID=123\nDISCORD_BOT_TOKEN=synthetic-secret\n')
            p.chmod(0o600)
            self.assertEqual(bot.read_config(p), (123, 'synthetic-secret'))
            p.chmod(0o644)
            with self.assertRaises(ValueError) as error:
                bot.read_config(p)
            self.assertNotIn('synthetic-secret', str(error.exception))
            p.chmod(0o600)
            p.write_text('DISCORD_ALLOWED_USER_ID=\nDISCORD_BOT_TOKEN=synthetic-secret\n')
            with self.assertRaises(ValueError):
                bot.read_config(p)
