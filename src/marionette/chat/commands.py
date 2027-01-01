"""Define chat commands once for parsing, authorization, execution and help."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import http.client
import json
import re
import time
from typing import TYPE_CHECKING

from marionette.chat import context
from marionette.chat.permissions import is_owner_account, require_command, require_owner
from marionette.logs import diagnostics
from marionette.tools import binding

if TYPE_CHECKING:
    from marionette.chat.turn import Turn


@dataclass(frozen=True, slots=True)
class Command:
    handler: Callable[[Turn], tuple[str, str]] | None
    description: str
    owner_only: bool
    terminal_only: bool = False
    refresh_setup: bool = False
    arguments: str = ''
    examples: tuple[tuple[str, str], ...] = ()

    def execute(self, turn: Turn) -> tuple[str, str]:
        if self.handler is None:
            raise ValueError('This command is handled by the terminal.')
        if self.owner_only:
            try:
                require_owner(turn.identity, turn.conversation.profiles)
            except PermissionError as error:
                return str(error), 'stop'
        answer, finish = self.handler(turn)
        if self.refresh_setup:
            turn.setup_reason = 'command'
            # Memory reset already rebound the surviving terminal profile.
            if finish != 'resetmemory' and turn.conversation.setup_refresh is not None:
                binding.bind_turn(turn.conversation, turn.identity, turn.identifier, count_only=True)
        return answer, finish


@dataclass(frozen=True, slots=True)
class Incoming:
    """The original text and its interpretation by the receiving interface."""
    text: str
    source: str
    name: str | None = None
    args: tuple[str, ...] = ()

    @property
    def command(self) -> Command | None:
        return COMMANDS.get(self.name)


def parse(message: str, source: str) -> Incoming:
    text = message.strip()
    if text.startswith('/'):
        head, *args = text.split()
        name = head[1:]
        command = COMMANDS.get(name)
        if (command and (source == 'terminal' or not command.terminal_only)
                and (not args or command.arguments)):
            return Incoming(message, source, name, tuple(args))
        if source == 'terminal' and message.startswith('/'):
            return Incoming(message, source, 'help')
    return Incoming(message, source)


def recognize(message, source):
    """Return just the command name for callers that don't process a turn."""
    return parse(message, source).name


def render_help(source='terminal', *, colored=False):
    """Keep ANSI presentation in terminal output, never Discord replies."""
    from marionette.interfaces.style import paint
    colored = colored and source == 'terminal'
    lines = [paint('Available commands:', 'success', colored)]
    for name, command in COMMANDS.items():
        if command.terminal_only and source != 'terminal':
            continue
        restrictions = []
        if command.owner_only:
            restrictions.append('owner')
        if command.terminal_only:
            restrictions.append('terminal')
        restriction = ' (' + ', '.join(restrictions) + ' only)' if restrictions else ''
        for args, description in ((command.arguments, command.description), *command.examples):
            usage = '/' + name + (' ' + args if args else '')
            lines.append(paint(usage, 'meta', colored) + ' — ' +
                         paint(description, 'data', colored) + paint(restriction, 'warning', colored))
    return '\n'.join(lines)


def _help(turn):
    return render_help(turn.message.source), 'stop'


def execute_clear(conversation, identity):
    """Called under the conversation lock. Authorize before touching history."""
    try:
        require_command('/clear', identity, conversation.key)
    except PermissionError as error:
        diagnostics.log(f'Command denied: /clear; {error}')
        return str(error)
    conversation.finish_preparation()
    conversation.history = []
    diagnostics.log(f'Chat history cleared: conversation={conversation.key}.')
    return 'Chat history cleared.'


def _clear(turn):
    turn.save_input()
    answer = execute_clear(turn.conversation, turn.identity)
    turn.save('assistant', 'notice', answer, 'stop')
    return answer, 'stop'


def _shutdown(turn):
    turn.save_input()
    answer = 'Shutting down Marionette. Saved memory will be kept.'
    turn.save('assistant', 'notice', answer, 'shutdown')
    turn.conversation.shutdown_requested = True
    diagnostics.log('Owner requested orderly shutdown.')
    return answer, 'shutdown'


def _reset_memory(turn):
    from marionette.memory.memory_reset import reset_memory
    # Both resets cross the existing recorder and Discord generation boundary.
    answer = reset_memory(turn.conversation, include_skills=turn.message.name == 'resetall')
    return answer, 'resetmemory'


def _reset_skills(turn):
    conversation = turn.conversation
    if conversation.skills is None:
        raise ValueError('Skill library unavailable.')
    store = conversation.store
    database = store.db.execute('PRAGMA database_list').fetchone()[2] if store else None
    conversation.skills.reset(database=database or None)
    return 'Skills reset. Original skills restored. Memory, chats and logs retained.', 'stop'


def _refresh_setup(turn):
    refresh = turn.conversation.setup_refresh
    if refresh is None:
        return 'Setup refresh unavailable.', 'stop'
    # The last model turn may have belonged to a guest or opted out of writes.
    binding.bind_turn(turn.conversation, turn.identity, turn.identifier, count_only=True)
    return 'Setup datasheet: ' + refresh(force=True), 'stop'


def _discord_control(turn):
    control = turn.conversation.discord_control
    if control is None:
        return 'Discord controls are unavailable in this session.', 'stop'
    action = control.start if turn.message.name == 'startdiscord' else control.stop
    return action(), 'stop'


def _ddm(turn):
    conversation = turn.conversation
    access = conversation.discord_access
    if access is None:
        return 'Discord access controls are unavailable in this session.', 'stop'
    usage = 'Usage: /ddm [on|off] or /ddm allow|block <Discord user ID or mention>'
    args = turn.message.args
    if len(args) == 2 and args[0] in ('allow', 'block'):
        match = re.fullmatch(r'([0-9]+)|<@!?([0-9]+)>', args[1])
        if not match or not 0 < int(match[1] or match[2]) < 2**64:
            return usage, 'stop'
        sender = str(int(match[1] or match[2]))
        if is_owner_account(conversation.profiles, 'discord', sender):
            return 'Owner access always stays open.', 'stop'
        allow = args[0] == 'allow'
        access.set_rule(sender, allow)
        return 'Discord user ' + sender + (' allowed.' if allow else ' blocked.'), 'stop'
    if args:
        if len(args) != 1 or args[0] not in ('on', 'off'):
            return usage, 'stop'
        access.set_enabled(args[0] == 'on')
    policy = access.policy()
    state = 'ON' if policy['allow_other_dms'] else 'OFF'
    return (f"Discord DMs: {state} — general access; allowed exceptions: {len(policy.get('allowed', []))}; "
            f"blocked: {len(policy.get('blocked', []))}. Your access stays open."), 'stop'


def _cancel(turn):
    return turn.conversation.cancel(turn.identity['source'], turn.identity['sender_id']), 'stop'


def _context(turn):
    conversation = turn.conversation
    binding.bind_turn(conversation, turn.identity, turn.identifier, count_only=True)
    tokens = context.count_retained(conversation.api, conversation.history)
    capacity, reserve = conversation.capacity, conversation.reserve
    remaining = context.remaining_input(capacity, reserve, tokens)
    return (f'Retained context (including tools and empty next-turn template): {tokens} / {capacity} tokens.\n'
            f'Reply allowance: {reserve}; remaining input budget: {remaining} tokens.\n'
            'New message text, metadata, notes and scratchpads also use that input budget.'), 'stop'


def _status(turn):
    from marionette.interfaces.operator_status import probe
    conversation = turn.conversation
    control = conversation.discord_control
    if control is None:
        return 'Operator connections are unavailable in this session.', 'stop'
    discord = probe(control.address) if control.address else None
    lines = ['Terminal: attached',
             'Discord: ' + (discord['discord'] if discord else 'unavailable')]
    if turn.message.name == 'status':
        health = 'unavailable'
        api = conversation.api
        try:
            with api.opener.open(api.address + '/health', timeout=2) as response:
                health = 'online' if json.loads(response.read(4096)).get('status') == 'ok' else 'unhealthy'
        except (OSError, ValueError, http.client.HTTPException):
            pass
        policy = conversation.discord_access.policy() if conversation.discord_access else {}
        lines = [f'Model: {health}', f'Uptime: {int(time.monotonic() - conversation.started_at)} seconds',
                 'General Discord DMs: ' + ('ON' if policy.get('allow_other_dms') else 'OFF') +
                 f"; allowed exceptions: {len(policy.get('allowed', []))}; blocked: {len(policy.get('blocked', []))}", *lines]
    return '\n'.join(lines), 'stop'


# In help order. Only /exit is consumed entirely by the terminal.
COMMANDS = {
    'help': Command(_help, 'Show all commands and their descriptions.', owner_only=False),
    'ddm': Command(_ddm, 'Set general Discord DM access; omit on/off to check. Per-user rules remain; '
                   'your access stays open.', owner_only=True, refresh_setup=True, arguments='[on|off]',
                   examples=(
                       ('allow <user>', 'Allow a Discord user ID or mention even when general DMs are off.'),
                       ('block <user>', 'Block a Discord user ID or mention even when general DMs are on.'),
                   )),
    'status': Command(_status, 'Show model availability, Discord, DM access and uptime.', owner_only=True),
    'connections': Command(_status, 'Show terminal and Discord connection states.', owner_only=True),
    'context': Command(_context, 'Show this conversation’s retained context usage and remaining budget.',
                       owner_only=False),
    'cancel': Command(_cancel, 'Stop current generation without clearing history or shutting down.', owner_only=True),
    'clear': Command(_clear, "Clear this conversation's active context; keep saved records and notes.", owner_only=False),
    'resetmemory': Command(_reset_memory, 'Clear memory, chats and logs. Skills and any personal details in them remain.',
                           owner_only=True, refresh_setup=True),
    'resetskills': Command(_reset_skills, 'Remove learned skills, overrides and revisions. Keep memory, chats and logs.',
                           owner_only=True),
    'resetall': Command(_reset_memory, 'Reset memory and skills. Keep permanent IDs, owner mapping and original skills.',
                        owner_only=True, refresh_setup=True),
    'shutdown': Command(_shutdown, 'Shut down Marionette and disconnect Discord; keep saved memory.', owner_only=True),
    'startdiscord': Command(_discord_control, 'Start the Discord connection in the background.',
                            owner_only=True, terminal_only=True, refresh_setup=True),
    'stopdiscord': Command(_discord_control, 'Disconnect Discord; keep main chat running.',
                           owner_only=True, terminal_only=True, refresh_setup=True),
    'refreshsetup': Command(_refresh_setup, 'Recheck setup and refresh the setup sheet.',
                            owner_only=True, terminal_only=True),
    'exit': Command(None, 'Exit main chat and disconnect Discord; keep saved memory.',
                    owner_only=False, terminal_only=True),
}

HELP_TEXT = render_help()
