"""Process one message under the conversation lock."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import TYPE_CHECKING

from marionette.chat import commands
from marionette.chat.context import MessageTooLarge, fit_history
from marionette.logs import diagnostics
from marionette.memory.contacts import message_with_identity
from marionette.tools import binding

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation


@dataclass(slots=True)
class Turn:
    conversation: Conversation
    message: commands.Incoming
    identifier: str
    sender_id: str | None = None
    display_name: str | None = None
    identity: dict | None = field(default=None, init=False)
    completed_exchange: bool = field(default=False, init=False)
    setup_reason: str | None = field(default=None, init=False)

    def run(self, on_delta):
        conversation = self.conversation
        if conversation.shutdown_requested:
            raise RuntimeError('Session is shutting down.')
        if conversation.resetting:
            raise RuntimeError('Memory reset incomplete; restart the application before continuing.')
        if conversation.api.closing.is_set():
            raise RuntimeError('Session is closing.')
        source = self.message.source
        command = self.message.command
        if source == 'discord' and not conversation.admits_discord(self.sender_id):
            return 'Discord DM access denied.', 'blocked'
        # Help is available without registering a contact or selecting a history.
        if self.message.name == 'help':
            return command.execute(self)
        if source == 'terminal' and conversation.profiles is not None and conversation.terminal_profile is None:
            return 'The previous profile was reset. Select a terminal profile first.', 'stop'

        self._resolve_sender()
        if command and command.handler:
            return command.execute(self)
        return self._generate(on_delta)

    def _resolve_sender(self):
        conversation = self.conversation
        source = self.message.source
        profiles = conversation.profiles
        if profiles is not None:
            if source == 'terminal':
                self.sender_id = conversation.terminal_profile['uuid']
            elif source == 'discord':
                self.sender_id = profiles.register_discord(self.sender_id, self.display_name)
            self.identity = profiles.resolve(source, self.sender_id)
            diagnostics.log('Sender identity: ' + json.dumps(self.identity, ensure_ascii=False))
        conversation.select(source, self.sender_id)
        diagnostics.log('Message input: ' + json.dumps(self.message.text, ensure_ascii=False))
        if self.identity is not None:
            self.identity['conversation_id'] = conversation.key

    def save(self, role, kind, content, status):
        conversation = self.conversation
        if conversation.store is not None:
            conversation.store.message(conversation.session_id, self.identifier, conversation.key,
                                       self.identity, self.message.source, self.sender_id, role, kind, content, status)

    def save_input(self):
        self.save('user', 'input', self.message.text, 'received')

    def _generate(self, on_delta):
        self.save_input()
        conversation = self.conversation
        text = self.message.text
        request_identity = binding.bind_turn(conversation, self.identity, self.identifier, message=text)
        try:
            return self._complete(request_identity, on_delta)
        finally:
            if conversation.browser_mode:
                binding.release_browser(conversation.api)

    def _fit(self, request_identity):
        conversation = self.conversation
        text = self.message.text

        def fit(identity):
            content = message_with_identity(text, identity) if identity else text
            return fit_history(conversation.history, content, conversation.api.count,
                               conversation.capacity, conversation.reserve)

        try:
            return fit(request_identity)
        except MessageTooLarge:
            # Persistent, character-limited pads can still exceed the token budget.
            # Leave room to inspect or clear them without deleting saved work.
            compact = dict(request_identity or {})
            omitted = [scope for key, scope in (('scratchpads', 'contact'), ('personal_scratchpads', 'personal'))
                       if compact.pop(key, None)]
            if not omitted:
                raise
            compact['scratchpads_omitted'] = {'scopes': omitted, 'reason': 'Input budget. Use read_scratchpads.'}
            diagnostics.log('Scratchpad snapshots omitted to fit input budget.')
            return fit(compact)

    def _complete(self, request_identity, on_delta):
        conversation = self.conversation
        text = self.message.text
        candidate, removed, tokens = self._fit(request_identity)
        diagnostics.log(f'Prompt budget: {tokens} tokens + {conversation.reserve} reply allowance < '
                        f'{conversation.capacity}; removed_exchanges={removed}.')
        if removed:
            diagnostics.log(f'Input-time rollover: removed_exchanges={removed}; preparing this request.')

        answer, finish = self._reply(candidate, on_delta)
        if finish == 'cancelled':
            return answer, finish
        if not answer.strip():
            raise RuntimeError('Model produced no final answer.')
        diagnostics.log(f'Reply completed: finish_reason={finish}.')
        self.save('assistant', 'answer', answer, finish)
        # Scratchpads, clocks and skill guidance belong to this request only.
        if request_identity is not self.identity:
            candidate = candidate[:-1] + [{'role': 'user', 'content': message_with_identity(text, self.identity)}]
        conversation.history = candidate + [{'role': 'assistant', 'content': answer}]
        self.completed_exchange = True
        return answer, finish

    def _reply(self, candidate, on_delta):
        conversation = self.conversation
        api = conversation.api
        reasoning = []

        def record_delta(kind, text):
            if kind == 'reasoning':
                reasoning.append(text)
            if on_delta is not None:
                on_delta(kind, text)

        finish = 'interrupted'
        try:
            with conversation.generation():
                answer, finish = api.reply(candidate, conversation.reserve,
                                           on_delta=record_delta if conversation.store is not None else on_delta)
            # A cancellation can arrive after the final token but before the lock closes.
            if self._cancelled():
                raise RuntimeError('Generation cancelled.')
            return answer, finish
        except (RuntimeError, OSError):
            if not self._cancelled():
                raise
            finish = 'cancelled'
            return 'Generation cancelled. Active history is unchanged; completed tool actions remain.', finish
        finally:
            if reasoning:
                self.save('assistant', 'reasoning', ''.join(reasoning), finish)

    def _cancelled(self):
        event = getattr(self.conversation.api, 'cancelled', None)
        return event is not None and event.is_set() is True
