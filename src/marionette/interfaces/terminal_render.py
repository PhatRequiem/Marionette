"""Terminal labels, colors and streamed replies for local and Discord turns."""
from __future__ import annotations

from typing import TYPE_CHECKING

from marionette.interfaces.style import COLORS, LENGTH_NOTICE, enabled, paint

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation
    from marionette.memory.soul import Soul


def color(kind: str) -> None:
    if enabled():
        print(COLORS[kind], end='', flush=True)


class ReplyDisplay:
    """One renderer per reply; inference supplies text without knowing its UI."""
    def __init__(self, soul: Soul | None = None):
        self.soul = soul
        self.answer = False

    def __call__(self, phase: str, text: str) -> None:
        if phase == 'reasoning':
            return
        if not self.answer:
            # A tool call may have changed the name during this turn.
            try:
                name = self.soul.current_name.strip() if self.soul else ''
            except (OSError, ValueError):
                name = ''
            color('answer_heading')
            print((name or 'Answer') + ':', flush=True)
            self.answer = True
            color('reply')
        print(text, end='', flush=True)


def show_ready(capacity: int, reserve: int) -> None:
    colored = enabled()
    print(paint('Ready.', 'meta', colored)
          + paint(' Context limit: ', 'data', colored) + paint(str(capacity), 'tokens', colored)
          + paint('; reasoning + answer allowance: ', 'data', colored) + paint(str(reserve), 'tokens', colored)
          + ' tokens. /clear starts fresh; /help lists reset options; /shutdown stops her (owner); /exit quits.')


def show_profile(profile: dict) -> None:
    print(paint('Terminal profile: ', 'meta', enabled()) + paint(profile['name'], 'ids', enabled()))


def show_terminal_source(conversation: Conversation) -> None:
    profile = conversation.terminal_profile
    if profile is None and conversation.profiles is not None:
        print('Terminal profile removed by reset. Press Enter to select a profile.', flush=True)
        return
    sender = profile['uuid'] if profile else 'local'
    print(paint('[Terminal · ', 'meta', enabled()) + paint(sender, 'ids', enabled())
          + paint(']', 'meta', enabled()), flush=True)


def show_prompt(conversation: Conversation) -> None:
    show_terminal_source(conversation)
    color('input')
    print('> ', end='', flush=True)


def show_discord_input(sender_id: str, message: str) -> None:
    print('\n')
    color('meta')
    print('[Discord · ', end='', flush=True)
    color('ids')
    print(sender_id, end='', flush=True)
    color('meta')
    print(']', flush=True)
    color('input')
    print(f'{message}\n', flush=True)
    color('data')


def show_length_notice(*, leading_newline: bool = False) -> None:
    color('warning')
    print(('\n' if leading_newline else '') + LENGTH_NOTICE)
