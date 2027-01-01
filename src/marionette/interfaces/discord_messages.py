"""Admit private Discord messages and serialize requests to the local conversation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sys
import time
from typing import TYPE_CHECKING

import discord

from marionette.interfaces import discord_delivery as delivery
from marionette.interfaces.connection import request
from marionette.interfaces.style import LENGTH_NOTICE
from marionette.persistence import reset_boundary

if TYPE_CHECKING:
    from marionette.interfaces.discord_bot import DMChat

TURN_ERRORS = (OSError, ValueError, RuntimeError, discord.HTTPException)


def _admitted(bot: DMChat, sender_id: int) -> bool:
    return sender_id == bot.owner or bot.access.admits(sender_id)


def _mark_generation(generation: str) -> None:
    sys.stdout.buffer.write(reset_boundary.marker(generation) + b'\n')
    sys.stdout.buffer.flush()


async def _cancel(bot: DMChat, message: discord.Message, generation: str) -> None:
    # Cancellation must reach main chat even while another turn holds the lock.
    result = await request(bot.address, '/cancel', message.author.id, generation=generation)
    if result.get('finish') != 'blocked':
        await bot.send_parts(message.channel, result['answer'], {'message_id': str(message.id)},
                             generation=generation, kind='notice')


async def handle_message(bot: DMChat, message: discord.Message) -> None:
    # Reject bots, groups and blocked users before inspecting or logging the contents.
    if message.author.bot or message.guild is not None or not isinstance(message.channel, discord.DMChannel):
        return
    if not _admitted(bot, message.author.id):
        return
    generation = reset_boundary.current_generation(bot.address)
    if message.content.strip() == '/cancel':
        await _cancel(bot, message, generation)
        return

    received = datetime.now(timezone.utc)
    started = time.monotonic()
    context = {
        'message_id': str(message.id),
        'log_message_id': f'discord:{message.id}',
        'sender_id': str(message.author.id),
        'channel_id': str(message.channel.id),
    }
    heartbeat = bot.heartbeat_ms()
    async with bot.turn_lock:
        # Admission policy and the memory generation can change while the DM waits.
        if not _admitted(bot, message.author.id) or generation != reset_boundary.current_generation(bot.address):
            return
        if generation:
            _mark_generation(generation)
        delivery.log('Discord message received.', **context, created_at=message.created_at.isoformat(),
                     received_at=received.isoformat(),
                     receipt_delay_ms=round((received - message.created_at).total_seconds() * 1000, 2),
                     heartbeat_ms=heartbeat)
        if message.id <= bot.last_message_ids.get(message.channel.id, 0):
            delivery.log('Discord duplicate/older message ignored.', **context)
            return
        # Keep channel watermarks across resets so replay cannot restore erased DMs.
        bot.last_message_ids[message.channel.id] = message.id
        await _Turn(bot, message, context, started, generation).run()


@dataclass(slots=True, repr=False)
class _Turn:
    """Carry a single admitted DM's timing and reset boundary through delivery."""
    bot: DMChat
    message: discord.Message
    context: dict[str, str]
    started: float
    generation: str
    phase: str = 'input'
    outcome: str = 'interrupted'
    local_start: float | None = None

    async def run(self) -> None:
        delivery.log('Discord turn started.', **self.context, adapter_queue_ms=delivery.elapsed(self.started))
        delivery.log('========== MESSAGE START | Discord delivery ==========', **self.context)
        try:
            if self.message.attachments or self.message.stickers:
                self.outcome = 'unsupported'
                await self._notice('Text only for now; please send your message without attachments.')
                return
            text = self.message.content.strip()
            if not text:
                self.outcome = 'ignored'
                delivery.log('Discord empty message ignored.', **self.context)
                return
            await self._respond(text)
        except TURN_ERRORS as error:
            self.outcome = 'failed'
            await self._report_failure(error)
        finally:
            delivery.log('========== MESSAGE END | Discord delivery ==========', **self.context, outcome=self.outcome)

    async def _respond(self, text: str) -> None:
        delivery.transcript('user', text, **self.context)
        async with self.message.channel.typing():
            self.phase = 'local_response'
            self.local_start = time.monotonic()
            result = await request(self.bot.address, text, self.message.author.id,
                                   message_id=self.context['log_message_id'], generation=self.generation,
                                   display_name=self.message.author.display_name)
            answer, finish = result['answer'], result['finish']
            if finish == 'blocked':
                self.outcome = 'blocked'
                return
            if finish == 'resetmemory':
                self.generation = reset_boundary.current_generation(self.bot.address)
                _mark_generation(self.generation)
            elif finish != 'shutdown' and self.generation != reset_boundary.current_generation(self.bot.address):
                return  # A terminal reset superseded this reply.

            timings = result.get('timings', {})
            delivery.log('Local response completed.', **self.context,
                         local_response_ms=delivery.elapsed(self.local_start), main_queue_ms=timings.get('main_queue_ms'),
                         processing_ms=timings.get('processing_ms'), finish_reason=finish)
            delivery.transcript('assistant', answer, **self.context)
            self.phase = 'delivery'
            generation = None if finish == 'shutdown' else self.generation
            if not await self.bot.send_parts(self.message.channel, answer, self.context, generation=generation):
                return

        delivery.log('Discord answer delivered.', **self.context, total_ms=delivery.elapsed(self.started))
        self.outcome = 'delivered'
        if finish == 'length':
            self.phase = 'notice'
            try:
                await self._notice(LENGTH_NOTICE)
            except TURN_ERRORS as error:
                # A failed notice must not suggest retrying an already delivered answer.
                delivery.log('Discord length notice failed.', **self.context, **delivery.error_fields(error))

    async def _notice(self, text: str, kind: str = 'notice') -> None:
        await self.bot.send_parts(self.message.channel, text, self.context, generation=self.generation, kind=kind)

    async def _report_failure(self, error: Exception) -> None:
        total_ms = delivery.elapsed(self.started)
        local_ms = delivery.elapsed(self.local_start) if self.phase == 'local_response' and self.local_start else None
        delivery.log('Discord turn failed; delivery may be partial; no automatic resend.',
                     **self.context, phase=self.phase, total_ms=total_ms,
                     local_response_ms=local_ms, **delivery.error_fields(error))
        try:
            await self._notice('This turn could not finish. Please try again; details are in the local logs.',
                               kind='error_notice')
        except (OSError, discord.HTTPException):
            pass  # The delivery log already contains the failure and numeric codes.
