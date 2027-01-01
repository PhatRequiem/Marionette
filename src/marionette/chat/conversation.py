"""Separate conversation histories with one serialized model and preparation worker."""
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
import queue
import threading
import time

from marionette.chat import commands
from marionette.chat.context import Preparation, reply_allowance
from marionette.chat.permissions import is_owner_account
from marionette.chat.turn import Turn
from marionette.logs import diagnostics


@dataclass(frozen=True, slots=True, kw_only=True)
class QueuedDM:
    """Keep the sender and reset boundary with the parsed message until display."""
    message: commands.Incoming
    sender_id: str
    epoch: str
    future: Future
    display_name: str | None = None
    message_id: str | None = None
    timings: dict | None = None
    queued_at: float = field(default_factory=time.monotonic)


class Conversation:
    """One history per terminal profile or Discord sender; one generation at a time."""
    def __init__(self, api, capacity, profiles=None, terminal_profile=None, contact_notes=None, store=None, session_id=None, soul=None):
        self.profiles, self.terminal_profile = profiles, terminal_profile
        self.contact_notes = contact_notes
        self.soul = soul
        self.skills = None
        self.browser_mode = None
        self.store, self.session_id = store, session_id
        self.api, self.capacity = api, capacity
        self.api.capacity = capacity
        self.reserve = reply_allowance(capacity)
        self.key = 'terminal:' + (terminal_profile['uuid'] if terminal_profile else 'local')
        self.histories = {}
        self.scratchpads = {}
        self.pending = None
        self.pending_key = None
        self.lock = threading.Lock()
        self.incoming: queue.Queue[QueuedDM] = queue.Queue()
        self.epoch = store.generation if store else ''
        self.resetting = False
        self.shutdown_requested = False
        self.discord_control = None
        self.setup_refresh = None
        self.discord_access = None
        self.started_at = time.monotonic()
        self.generating = False
        self.generation_lock = threading.Lock()

    @property
    def history(self):
        return self.histories.setdefault(self.key, [])

    @history.setter
    def history(self, value):
        self.histories[self.key] = value

    def select(self, source, sender_id):
        if source not in ('terminal', 'discord'):
            raise ValueError('Unknown message source.')
        self.key = source + ':' + (str(sender_id) if sender_id is not None else 'local')
        diagnostics.log(f'Conversation selected: {self.key}.')

    def finish_preparation(self):
        # Commit to the conversation that started the worker, before switching
        # the model/tool binding. Only one worker ever owns the shared API.
        if self.pending is not None:
            self.histories[self.pending_key] = self.pending.result()
            self.pending = None
            self.pending_key = None

    def admits_discord(self, sender_id):
        return (self.discord_access is None or self.discord_access.admits(sender_id)
                or is_owner_account(self.profiles, 'discord', str(sender_id)))

    def submit_discord(self, message, *, sender_id, timings=None, message_id=None, generation=None, display_name=None):
        # The terminal thread owns rendering, including while awaiting local input.
        epoch = self.epoch if generation is None else generation
        if self.resetting or epoch != self.epoch:
            return 'Message discarded because memory was reset. Please send it again.', 'stop'
        incoming = commands.parse(message, 'discord')
        if incoming.name == 'cancel':
            return self.cancel(source='discord', sender_id=str(sender_id)), 'stop'
        future = Future()
        self.incoming.put(QueuedDM(message=incoming, sender_id=str(sender_id), epoch=epoch, future=future,
                                   display_name=display_name, message_id=message_id, timings=timings))
        while not self.api.closing.is_set():
            try:
                return future.result(timeout=.1)
            except TimeoutError:
                if future.done():
                    return future.result()  # Also handle completion at the timeout boundary.
        raise RuntimeError('Session is closing.')

    def cancel(self, source='terminal', sender_id=None):
        # This also runs outside a Turn while another sender owns the model.
        sender = str(sender_id) if source == 'discord' else (self.terminal_profile or {}).get('uuid')
        if not is_owner_account(self.profiles, source, sender):
            return 'Access Denied'
        with self.generation_lock:
            if not self.generating:
                return 'No generation is running.'
            self.api.cancel_reply()
        return 'Cancellation requested. Completed tool actions are not undone.'

    @contextmanager
    def generation(self):
        """Allow an owner to cancel while the turn lock is held, even during a tool call."""
        with self.generation_lock:
            if hasattr(self.api, 'cancelled'):
                self.api.cancelled.clear()
            self.generating = True
        try:
            yield
        finally:
            with self.generation_lock:
                self.generating = False

    def turn(self, message, *, on_delta=None, source='terminal', sender_id=None, message_id=None, display_name=None):
        """Process raw text from a caller without an input loop."""
        return self.process(commands.parse(message, source), on_delta=on_delta, sender_id=sender_id,
                            message_id=message_id, display_name=display_name)

    def process(self, message: commands.Incoming, *, on_delta=None, sender_id=None, message_id=None, display_name=None):
        """Serialize a parsed message with the previous and next preparation workers."""
        identifier = diagnostics.message_id(message_id)
        with self.lock:
            self.finish_preparation()
            turn = Turn(self, message, identifier, sender_id, display_name)
            with diagnostics.message_scope(identifier, 'processing') as mark_cancelled:
                answer, finish = turn.run(on_delta)
                if finish == 'cancelled':
                    mark_cancelled()
            if turn.completed_exchange:
                self.pending_key = self.key
                self.pending = Preparation(self.api, self.history, self.capacity, self.reserve,
                                           message_id=identifier)
            if self.setup_refresh is not None:
                self.setup_refresh(reason=turn.setup_reason)
            return answer, finish
