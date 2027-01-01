"""Process terminal input and queued Discord turns on the main chat thread."""
from __future__ import annotations

import http.client
import queue
import time
from typing import TYPE_CHECKING

from marionette.chat import commands
from marionette.interfaces.style import enabled
from marionette.interfaces.terminal_input import CancelInput, select_profile
from marionette.interfaces.terminal_render import (
    ReplyDisplay, color, show_discord_input, show_length_notice, show_profile,
    show_prompt, show_ready as show_ready, show_terminal_source as show_terminal_source,
)

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation


def display_discord(conversation: Conversation, inputs: CancelInput | None = None) -> bool:
    """Consume at most one queued DM. Check freshness and access before displaying it."""
    try:
        queued = conversation.incoming.get_nowait()
    except queue.Empty:
        return False
    future = queued.future
    if queued.epoch != conversation.epoch:
        future.set_result(('Message discarded because memory was reset. Please send it again.', 'stop'))
        return True
    if not conversation.admits_discord(queued.sender_id):
        future.set_result(('Discord DM access denied.', 'blocked'))
        return True
    processing_start = time.monotonic()
    timings = queued.timings
    if timings is not None:
        timings['main_queue_ms'] = round((processing_start - queued.queued_at) * 1000, 2)
    show_discord_input(queued.sender_id, queued.message.text)
    try:
        with (inputs or CancelInput()).watch(conversation):
            answer, finish = conversation.process(
                queued.message, on_delta=ReplyDisplay(conversation.soul), sender_id=queued.sender_id,
                message_id=queued.message_id, display_name=queued.display_name)
        if queued.message.command:
            color('meta')
            print(answer)
        if finish == 'cancelled':
            print(answer)
        if finish == 'length':
            show_length_notice(leading_newline=True)
        if timings is not None:
            timings['processing_ms'] = round((time.monotonic() - processing_start) * 1000, 2)
        future.set_result((answer, finish))
    except (ValueError, RuntimeError, OSError, http.client.HTTPException) as error:
        color('data')
        color('error')
        print(f'\nDiscord request failed: {error}')
        future.set_exception(error)
    finally:
        color('data')
        print('\n')
    return True


def _read_message(conversation: Conversation, inputs: CancelInput, external: bool) -> str | None:
    print()
    show_prompt(conversation)
    try:
        while external:
            if getattr(conversation, 'setup_refresh', None):
                conversation.setup_refresh()
            if display_discord(conversation, inputs):
                inputs.sync(conversation)
                if conversation.shutdown_requested:
                    return None
                show_prompt(conversation)
            if inputs.ready():
                break

        message = inputs.readline()
        if conversation.profiles is not None and conversation.terminal_profile is None:
            # A reset can remove a terminal profile while a Discord DM is being handled.
            if message.strip() == '/exit':
                return None
            if not message.strip():
                conversation.terminal_profile = select_profile(conversation.profiles)
                show_profile(conversation.terminal_profile)
            return ''
        return message
    except EOFError:
        return None
    finally:
        color('data')


def _command(conversation: Conversation, inputs: CancelInput, incoming: commands.Incoming) -> None:
    try:
        answer, _ = conversation.process(incoming)
        inputs.sync(conversation)
    except (ValueError, RuntimeError, OSError) as error:
        answer = str(error)
    color('meta')
    print(answer)
    color('data')


def _reply(conversation: Conversation, inputs: CancelInput, incoming: commands.Incoming) -> None:
    try:
        try:
            with inputs.watch(conversation):
                answer, finish = conversation.process(incoming, on_delta=ReplyDisplay(conversation.soul))
            if finish == 'cancelled':
                print(answer)
        finally:
            color('data')
        print()
        if finish == 'length':
            show_length_notice()
            color('data')
    except (ValueError, RuntimeError, OSError, http.client.HTTPException) as error:
        color('error')
        print(f'\n{error}\nConversation history is unchanged; you can retry.')
        color('data')


def run(conversation: Conversation, *, external: bool = False) -> None:
    inputs = CancelInput()
    while True:
        inputs.sync(conversation)
        message = _read_message(conversation, inputs, external)
        if message is None:
            return
        if not message.strip():
            continue
        incoming = commands.parse(message, 'terminal')
        if incoming.name == 'exit':
            return
        print()
        if incoming.name == 'help':
            print(commands.render_help('terminal', colored=enabled()))
        elif incoming.command:
            _command(conversation, inputs, incoming)
            if conversation.shutdown_requested:
                return
        else:
            _reply(conversation, inputs, incoming)
