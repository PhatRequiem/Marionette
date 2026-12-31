"""Separate conversation histories with one serialized model and preparation worker."""
from concurrent.futures import Future
import json
import queue
import re
import threading
import time

import diagnostics
from context import Preparation, fit_history
from contacts import message_with_identity
from permissions import other_notes_question
from commands import render_help, execute_clear, recognize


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
        self.reserve = min(32768, capacity // 2)
        self.key = 'terminal:' + (terminal_profile['uuid'] if terminal_profile else 'local')
        self.histories = {}
        self.scratchpads = {}
        self.pending = None
        self.pending_key = None
        self.lock = threading.Lock()
        self.incoming = queue.Queue()
        self.epoch = store.generation if store else ''
        self.resetting = False
        self.shutdown_requested = False
        self.discord_control = None
        self.setup_refresh = None
        self.discord_access = None
        self.started_at = time.monotonic()
        self.generating = False
        self.generation_lock = threading.Lock()

    def bind_soul(self, identity):
        if self.soul is None:
            return
        from permissions import require_reset
        # Every contact sees the shared identity. Only the resolved owner can change it.
        tool = self.soul.bind(self.api)
        self.api.tools = tuple(t for t in getattr(self.api, "tools", ()) if t.name != tool.name)
        try:
            require_reset(identity, self.profiles)
        except PermissionError:
            return
        self.api.tools += (tool,)

    def bind_browser(self, identity, message=''):
        if not isinstance(getattr(self.api, 'tools', None), (tuple, list)):
            return
        self.api.tools = tuple(t for t in self.api.tools if t.name != 'browser')
        if not self.browser_mode:
            return
        from permissions import require_reset
        from browser_tool import Browser
        try:
            require_reset(identity, self.profiles)
        except PermissionError:
            return
        history = (entry['content'] for entry in self.history if entry['role'] == 'user') if message else ()
        self.api.tools += (Browser(message, self.browser_mode, self.api.is_set,
                                   identity=identity, history=history),)

    def bind_turn(self, identity, identifier, *, count_only=False, message=''):
        """Refresh the same sender-specific schemas for /context and generation."""
        # A standalone greeting never needs a tool. Keep the registry intact for operator views.
        if hasattr(self.api, 'direct_reply'):
            self.api.excluded_tools = set()
            self.api.capability_requested = False
            self.api.count_requested = bool(self.skills is not None and re.search(r'\bhow many\b', message, re.I)
                                            and not re.search(r'\b(range|estimate|approximately|roughly|guess)\b',
                                                              message, re.I))
            if self.skills is not None and message:
                from contact_notes import NoSaveRequested, UnsupportedNote, check_note_source
                from skills import capability_question
                if capability_question(message):
                    self.api.capability_requested = True
                    self.api.excluded_tools.add('manage_skill')
                # Keep the registry intact. A question alone is no source for a profile edit.
                try:
                    check_note_source(message, {})
                except NoSaveRequested:
                    from coordination import WRITE_TOOLS
                    self.api.excluded_tools.update(WRITE_TOOLS)
                except UnsupportedNote:
                    self.api.excluded_tools.add('update_contact_notes')
                    if not re.search(r"\b(soul|identity|yourself|personality|your (?:name|role|traits))\b",
                                     message, re.I):
                        self.api.excluded_tools.add('update_soul')
            self.api.direct_reply = bool(self.skills is not None and re.fullmatch(
                r"(?:(?:hi|hello|hey)(?: there)?|good (?:morning|afternoon|evening|night)|thanks|thank you|"
                r"how are you|nice to meet you)[.!? ]*", message.strip(), re.I))
        if self.contact_notes is not None:
            if identity is None:
                raise ValueError('Contact notes require a resolved sender identity.')
            from contact_notes import LIMIT, UpdateContactNotes
            content = None if count_only else self.contact_notes.current(identity)
            # turn() joins the previous worker before rebinding the current-contact tool.
            notes = UpdateContactNotes(self.contact_notes, identity, content, message=message)
            self.api.tools = tuple(t for t in getattr(self.api, "tools", ())
                                   if t.name != "update_contact_notes") + (notes,)
            if not count_only:
                identity['contact_notes'] = {'content': content, 'characters': len(content),
                                             'character_limit': LIMIT}
                diagnostics.log(f"Contact notes supplied: contact_uuid={identity['contact_uuid']}; characters={len(content)}; limit={LIMIT}.")
        self.bind_soul(identity)
        # Keep working data in the current request only. Never replay stale copies.
        request_identity = identity
        # Lightweight transports without a model tool registry need no Qwen-Agent imports.
        if identity is not None and hasattr(self.api, 'tools'):
            pads = self.bind_scratchpads(identity['contact_uuid'])
            if any(pads.contents.values()):
                request_identity = dict(identity, scratchpads=pads.read())
        self.bind_skills(identity, identifier, message)
        self.bind_log_query(identifier)
        self.bind_browser(request_identity, message)
        if self.skills is not None and message and identity is not None and not count_only:
            from turn_clock import clock_context
            clock = clock_context(message, identity.get('timezone'))
            if getattr(self.api, "direct_reply", False):
                # A greeting needs no profile dump, scratchpad or internal identifiers.
                request_identity = dict(preferred_name=identity.get('preferred_name'), clock=clock)
            else:
                request_identity = dict(request_identity, clock=clock)
                guidance = self.skills.turn_guidance(message)
                if guidance:
                    request_identity['foundational_skill'] = guidance
                    diagnostics.log('Automatic skill guidance: ' + guidance['name'])
        return request_identity

    def bind_skills(self, identity, identifier=None, message=''):
        if self.skills is not None:
            from skill_tools import bind
            bind(self.api, self.skills, identity, self.profiles, identifier, message)

    def bind_scratchpads(self, contact_uuid):
        from scratchpads import Scratchpads
        if contact_uuid not in self.scratchpads:
            self.scratchpads[contact_uuid] = Scratchpads()
        pads = self.scratchpads[contact_uuid]
        pads.bind(self.api)
        return pads

    def bind_log_query(self, identifier=None):
        if self.store is None or not self.session_id:
            return
        from pathlib import Path
        import os
        from log_tool import QueryLogs
        database = self.store.db.execute('PRAGMA database_list').fetchone()[2]
        if not database:
            return  # RAM-only test stores have no read-only database path.
        root = Path(__file__).resolve().parents[2]
        tool = QueryLogs(database=database, session=self.session_id,
                         conversation=self.key, before_message_id=identifier,
                         datasheet=Path(os.environ.get('MARIONETTE_SETUP_DATASHEET_PATH', root / 'docs/setup-datasheet.md')),
                         socket_path=os.environ.get('MARIONETTE_SESSION_SOCKET'))
        self.api.tools = tuple(t for t in getattr(self.api, 'tools', ()) if t.name != tool.name) + (tool,)

    @property
    def history(self):
        return self.histories.setdefault(self.key, [])

    @history.setter
    def history(self, value):
        self.histories[self.key] = value

    def finish_preparation(self):
        # Commit to the conversation that started the worker, before switching
        # the model/tool binding. Only one worker ever owns the shared API.
        if self.pending is not None:
            self.histories[self.pending_key] = self.pending.result()
            self.pending = None
            self.pending_key = None

    def admits_discord(self, sender_id):
        if self.discord_access is None or self.discord_access.admits(sender_id):
            return True
        if not self.profiles:
            return False
        try:
            identity = self.profiles.resolve('discord', str(sender_id))
        except ValueError:
            return False
        return identity['contact_uuid'] == self.profiles.data['owner_uuid']

    def submit_discord(self, message, *, sender_id, timings=None, message_id=None, generation=None, display_name=None):
        # The terminal thread owns rendering, including while awaiting local input.
        epoch = self.epoch if generation is None else generation
        if self.resetting or epoch != self.epoch:
            return 'Message discarded because memory was reset. Please send it again.', 'stop'
        if recognize(message, 'discord') == 'cancel':
            return self.cancel(source='discord', sender_id=str(sender_id)), 'stop'
        future = Future()
        future.memory_epoch = epoch
        future.discord_display_name = display_name
        self.incoming.put((message, sender_id, future, time.monotonic(), timings, message_id))
        while not self.api.closing.is_set():
            try:
                return future.result(timeout=.1)
            except TimeoutError:
                if future.done():
                    return future.result()  # Also handle completion at the timeout boundary.
        raise RuntimeError('Session is closing.')

    def cancel(self, source='terminal', sender_id=None):
        from permissions import require_reset
        try:
            sender = str(sender_id) if source == 'discord' else self.terminal_profile['uuid']
            require_reset(self.profiles.resolve(source, sender), self.profiles)
        except (PermissionError, ValueError, TypeError, AttributeError, KeyError):
            return 'Access Denied'
        with self.generation_lock:
            if not self.generating:
                return 'No generation is running.'
            self.api.cancel_reply()
        return 'Cancellation requested. Completed tool actions are not undone.'

    def turn(self, message, *, on_delta=None, source="terminal", sender_id=None, message_id=None, display_name=None):
        identifier = diagnostics.message_id(message_id)
        with self.lock:
            self.finish_preparation()
            with diagnostics.message_scope(identifier, 'processing') as mark_cancelled:
                result = self._turn(message, on_delta=on_delta, source=source, sender_id=sender_id, identifier=identifier, display_name=display_name)
                if result[1] == 'cancelled':
                    mark_cancelled()
            if result[1] not in ('blocked', 'cancelled') and recognize(message, source) not in ('clear', 'resetmemory', 'resetskills', 'resetall', 'shutdown', 'startdiscord', 'stopdiscord', 'refreshsetup', 'help', 'ddm', 'status', 'connections', 'context', 'cancel'):
                self.pending_key = self.key
                self.pending = Preparation(self.api, self.history, self.capacity, self.reserve,
                                           message_id=identifier)
            if self.setup_refresh is not None:
                self.setup_refresh(reason='command' if result[0] != 'Access Denied' and recognize(message, source) in ('startdiscord', 'stopdiscord', 'resetmemory', 'resetall', 'ddm') else None)
            return result

    def _turn(self, message, *, on_delta, source, sender_id, identifier, display_name=None):
        if self.shutdown_requested:
            raise RuntimeError('Session is shutting down.')
        if self.resetting:
            raise RuntimeError('Memory reset incomplete; restart the application before continuing.')
        if self.api.closing.is_set():
            raise RuntimeError('Session is closing.')
        if source == 'discord' and not self.admits_discord(sender_id):
            return 'Discord DM access denied.', 'blocked'
        if recognize(message, source) == 'help':
            return render_help(source), 'stop'
        identity = None
        if self.profiles is not None:
            if source == 'terminal' and self.terminal_profile is None:
                return 'The previous profile was reset. Select a terminal profile first.', 'stop'
            sender_id = sender_id if source != 'terminal' else self.terminal_profile['uuid']
            if source == 'discord':
                sender_id = self.profiles.register_discord(sender_id, display_name)
            identity = self.profiles.resolve(source, sender_id)
            diagnostics.log('Sender identity: ' + json.dumps(identity, ensure_ascii=False))
        if source not in ('terminal', 'discord'):
            raise ValueError('Unknown message source.')
        self.key = source + ':' + (str(sender_id) if sender_id is not None else 'local')
        diagnostics.log(f'Conversation selected: {self.key}.')
        diagnostics.log('Message input: ' + json.dumps(message, ensure_ascii=False))
        if identity is not None:
            identity['conversation_id'] = self.key
        def save(role, kind, content, status):
            if self.store is not None:
                self.store.message(self.session_id, identifier, self.key, identity, source,
                                   sender_id, role, kind, content, status)
        if recognize(message, source) in ('status', 'connections', 'context', 'cancel'):
            if recognize(message, source) == 'context':
                self.bind_turn(identity, identifier, count_only=True)
            from commands import execute_operator
            return execute_operator(self, recognize(message, source), identity), 'stop'
        if recognize(message, source) == 'ddm':
            from permissions import require_reset
            try:
                require_reset(identity, self.profiles)
            except PermissionError as error:
                return str(error), 'stop'
            parts = message.strip().split()
            if self.discord_access is None:
                return 'Discord access controls are unavailable in this session.', 'stop'
            usage = 'Usage: /ddm [on|off] or /ddm allow|block <Discord user ID or mention>'
            if len(parts) == 3 and parts[1] in ('allow', 'block'):
                import re
                match = re.fullmatch(r'([0-9]+)|<@!?([0-9]+)>', parts[2])
                if not match or not 0 < int(match[1] or match[2]) < 2**64:
                    return usage, 'stop'
                sender = str(int(match[1] or match[2]))
                try:
                    target = self.profiles.resolve('discord', sender)
                except ValueError:
                    target = None
                if target and target['contact_uuid'] == self.profiles.data['owner_uuid']:
                    return 'Owner access always stays open.', 'stop'
                self.discord_access.set_rule(sender, parts[1] == 'allow')
                return 'Discord user ' + sender + (' allowed.' if parts[1] == 'allow' else ' blocked.'), 'stop'
            if len(parts) > 2 or (len(parts) == 2 and parts[1] not in ('on', 'off')):
                return usage, 'stop'
            if len(parts) == 2:
                self.discord_access.set_enabled(parts[1] == 'on')
            policy = self.discord_access.policy()
            state = ('ON' if policy['allow_other_dms'] else 'OFF') + ' — general access; allowed exceptions: ' + str(len(policy.get('allowed', []))) + '; blocked: ' + str(len(policy.get('blocked', []))) + '.'
            return 'Discord DMs: ' + state + ' Your access stays open.', 'stop'
        if recognize(message, source) in ('startdiscord', 'stopdiscord', 'refreshsetup'):
            from permissions import require_reset
            try:
                require_reset(identity, self.profiles)
            except PermissionError as error:
                return str(error), 'stop'
            if recognize(message, source) == 'refreshsetup':
                return ('Setup datasheet: ' + self.setup_refresh(force=True) if self.setup_refresh else 'Setup refresh unavailable.'), 'stop'
            if self.discord_control is None:
                return 'Discord controls are unavailable in this session.', 'stop'
            action = self.discord_control.start if recognize(message, source) == 'startdiscord' else self.discord_control.stop
            return action(), 'stop'
        if recognize(message, source) == 'shutdown':
            from permissions import require_reset
            try:
                require_reset(identity, self.profiles)  # Same saved-owner authorization, no reset.
            except PermissionError as error:
                return str(error), 'stop'
            save('user', 'input', message, 'received')
            answer = 'Shutting down Marionette. Saved memory will be kept.'
            save('assistant', 'notice', answer, 'shutdown')
            self.shutdown_requested = True
            diagnostics.log('Owner requested orderly shutdown.')
            return answer, 'shutdown'
        command = recognize(message, source)
        if command in ('resetmemory', 'resetskills', 'resetall'):
            from permissions import require_reset
            from memory_reset import reset_memory
            try:
                require_reset(identity, self.profiles)
            except PermissionError as error:
                return str(error), 'stop'
            if command == 'resetskills':
                if self.skills is None:
                    raise ValueError('Skill library unavailable.')
                database = self.store.db.execute('PRAGMA database_list').fetchone()[2] if self.store else None
                self.skills.reset(database=database or None)
                return 'Skills reset. Original skills restored. Memory, chats and logs retained.', 'stop'
            # Both memory resets cross the existing recorder/Discord generation boundary.
            return reset_memory(self, include_skills=command == 'resetall'), 'resetmemory'
        save('user', 'input', message, 'received')
        if recognize(message, source) == 'clear':
            answer = execute_clear(self, identity)
            save('assistant', 'notice', answer, 'stop')
            return answer, 'stop'
        request_identity = self.bind_turn(identity, identifier, message=message)
        candidate, removed, tokens = fit_history(
            self.history, message_with_identity(message, request_identity) if identity else message,
            self.api.count, self.capacity, self.reserve)
        diagnostics.log(f'Prompt budget: {tokens} tokens + {self.reserve} reply allowance < '
            f'{self.capacity}; removed_exchanges={removed}.')
        if removed:
            diagnostics.log(f'Input-time rollover: removed_exchanges={removed}; preparing this request.')
        # The caller decides how streamed reasoning and answers are displayed.
        reasoning = []
        def record_delta(kind, text):
            if kind == 'reasoning':
                reasoning.append(text)
            if on_delta is not None:
                on_delta(kind, text)
        finish = 'interrupted'
        try:
            with self.generation_lock:
                if hasattr(self.api, 'cancelled'):
                    self.api.cancelled.clear()
                self.generating = True
            if self.skills is not None and identity and other_notes_question(message):
                diagnostics.log('Answered contact note scope question from sender binding.')
                answer = ('No. I can only read notes and scratchpads for the current contact. '
                          'A name or account ID cannot switch whose notes I can access.')
                finish = 'stop'
                record_delta('answer', answer)
            else:
                answer, finish = self.api.reply(candidate, self.reserve,
                                                on_delta=record_delta if self.store is not None else on_delta)
            with self.generation_lock:
                if getattr(self.api, 'cancelled', None) is not None and self.api.cancelled.is_set() is True:
                    raise RuntimeError('Generation cancelled.')
                self.generating = False
        except (RuntimeError, OSError) as error:
            if getattr(self.api, 'cancelled', None) is not None and self.api.cancelled.is_set() is True:
                finish = 'cancelled'
                return 'Generation cancelled. Active history is unchanged; completed tool actions remain.', finish
            raise
        finally:
            with self.generation_lock:
                self.generating = False
            if self.browser_mode:
                self.bind_browser(identity)
            if reasoning:
                save('assistant', 'reasoning', ''.join(reasoning), finish)
        if not answer.strip():
            raise RuntimeError('Model produced no final answer.')
        diagnostics.log(f'Reply completed: finish_reason={finish}.')
        save('assistant', 'answer', answer, finish)
        if request_identity is not identity:
            candidate = candidate[:-1] + [{'role': 'user', 'content': message_with_identity(message, identity)}]
        self.history = candidate + [{'role': 'assistant', 'content': answer}]
        return answer, finish
