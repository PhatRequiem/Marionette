"""Terminal profile selection and cancellable, ordered line input."""
from __future__ import annotations

import codecs
from collections.abc import Iterator
from contextlib import contextmanager
import os
import queue
import select
import sys
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation
    from marionette.memory.contacts import ContactProfiles


def select_profile(profiles: ContactProfiles) -> dict:
    while True:
        print('\nWho is chatting?', flush=True)
        choices = profiles.terminal_profiles
        for number, profile in enumerate(choices, 1):
            print(f'{number}. {profile["name"]}')
        print(f'{len(choices) + 1}. Add new terminal profile', flush=True)
        choice = input('Profile: ').strip()
        if choice.isascii() and choice.isdecimal():
            number = int(choice)
            if 1 <= number <= len(choices):
                return choices[number - 1]
            if number == len(choices) + 1:
                try:
                    return profiles.add(input('Name: '))
                except ValueError as error:
                    print(error)
                    continue
        print('Choose a listed number.')


class CancelInput:
    """Read interactive /cancel during a turn; preserve other typed lines in order."""
    def __init__(self):
        self.deferred: queue.Queue[str] = queue.Queue()
        self.boundary = None

    def sync(self, conversation: Conversation) -> None:
        # The terminal thread alone changes profiles/epochs. Its reader has
        # joined before this check, including after a Discord-triggered reset.
        profile = conversation.terminal_profile
        boundary = (conversation.epoch, profile['uuid'] if profile else None)
        if self.boundary is not None and self.boundary != boundary:
            self.deferred = queue.Queue()
            if sys.stdin.isatty():
                import termios
                try:
                    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
                except (OSError, termios.error):
                    pass  # A disconnected terminal can no longer supply input.
        self.boundary = boundary

    def ready(self) -> bool:
        """Allow the terminal loop to poll Discord while waiting for a line."""
        return not self.deferred.empty() or bool(select.select([sys.stdin], [], [], 0.1)[0])

    def readline(self) -> str:
        return self.deferred.get_nowait() if not self.deferred.empty() else input()

    def _read_during_turn(self, conversation: Conversation, stop: threading.Event) -> None:
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        buffered = ''
        while not stop.is_set():
            if not select.select([sys.stdin], [], [], 0.05)[0]:
                continue
            raw = os.read(sys.stdin.fileno(), 65536)
            if not raw:
                break
            buffered += decoder.decode(raw)
            while '\n' in buffered:
                line, buffered = buffered.split('\n', 1)
                if line.strip() == '/cancel':
                    print('\n' + conversation.cancel(), flush=True)
                else:
                    self.deferred.put(line)
        if buffered:
            self.deferred.put(buffered)

    @contextmanager
    def watch(self, conversation: Conversation) -> Iterator[None]:
        if not sys.stdin.isatty():
            yield
            return
        stop = threading.Event()
        thread = threading.Thread(target=self._read_during_turn, args=(conversation, stop),
                                  name='terminal-cancel', daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
