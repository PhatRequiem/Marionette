"""Recognize supported chat commands and execute conversation-scoped actions."""
from marionette.chat.permissions import require_command
from marionette.logs import diagnostics

HELP_TEXT = """Available commands:
/help — Show all commands and their descriptions.
/ddm [on|off] — Set general Discord DM access; omit on/off to check. Per-user rules remain; your access stays open. (owner only)
/ddm allow <user> — Allow a Discord user ID or mention even when general DMs are off. (owner only)
/ddm block <user> — Block a Discord user ID or mention even when general DMs are on. (owner only)
/status — Show model availability, Discord, DM access and uptime. (owner only)
/connections — Show terminal and Discord connection states. (owner only)
/context — Show this conversation’s retained context usage and remaining budget.
/cancel — Stop current generation without clearing history or shutting down. (owner only)
/clear — Clear this conversation's active context; keep saved records and notes.
/resetmemory — Clear memory, chats and logs. Skills and any personal details in them remain. (owner only)
/resetskills — Remove learned skills, overrides and revisions. Keep memory, chats and logs. (owner only)
/resetall — Reset memory and skills. Keep permanent IDs, owner mapping and original skills. (owner only)
/shutdown — Shut down Marionette and disconnect Discord; keep saved memory. (owner only)
/startdiscord — Start the Discord connection in the background. (owner, terminal only)
/stopdiscord — Disconnect Discord; keep main chat running. (owner, terminal only)
/refreshsetup — Recheck setup and refresh the setup sheet. (owner, terminal only)
/exit — Exit main chat and disconnect Discord; keep saved memory. (terminal only)"""


def render_help(source='terminal', *, colored=False):
    """Keep ANSI presentation in terminal output, never Discord replies."""
    from marionette.interfaces.style import paint
    colored = colored and source == 'terminal'
    lines = [paint('Available commands:', 'success', colored)]
    for line in HELP_TEXT.splitlines()[1:]:
        if source == 'discord' and 'terminal only)' in line:
            continue
        command, description = line.split(' — ', 1)
        restriction = ''
        if description.endswith(')') and ' (' in description:
            description, restriction = description.rsplit(' (', 1)
            restriction = ' (' + restriction
        lines.append(paint(command, 'meta', colored) + ' — ' +
                     paint(description, 'data', colored) + paint(restriction, 'warning', colored))
    return '\n'.join(lines)


def recognize(message, source):
    """Recognize shared commands while preserving terminal-only controls."""
    command = message.strip()
    if command.split()[:1] == ['/ddm']:
        return 'ddm'
    if command in ('/status', '/connections', '/context', '/cancel'):
        return command[1:]
    if command == '/help':
        return 'help'
    if command == '/shutdown':
        return 'shutdown'
    if command in ('/resetmemory', '/resetskills', '/resetall'):
        return command[1:]
    if command == '/clear':
        return 'clear'
    if source == 'terminal':
        if command in ('/startdiscord', '/stopdiscord', '/refreshsetup'):
            return command[1:]
        if command == '/exit':
            return 'exit'
        if message.startswith('/'):
            return 'help'
    return None


def execute_clear(conversation, identity):
    """Called under the conversation lock; authorize before touching history."""
    try:
        require_command('/clear', identity, conversation.key)
    except PermissionError as error:
        diagnostics.log(f'Command denied: /clear; {error}')
        return str(error)
    conversation.finish_preparation()
    conversation.history = []
    diagnostics.log(f'Chat history cleared: conversation={conversation.key}.')
    return 'Chat history cleared.'


def execute_operator(conversation, command, identity):
    """Operator observations/actions use existing local components, never generation."""
    from marionette.chat.permissions import require_reset
    import json
    import time
    import http.client
    c = conversation
    if command != 'context':
        try:
            require_reset(identity, c.profiles)
        except PermissionError as error:
            return str(error)
    if command == 'cancel':
        return c.cancel(identity['source'], identity['sender_id'])
    if command == 'context':
        # Match the rollover probe. Qwen requires a user turn even on a fresh
        # conversation and formats preceding answers differently before one.
        tokens = c.api.count(c.history + [{'role': 'user', 'content': ''}])
        remaining = max(0, c.capacity - c.reserve - tokens - 1)
        return (f'Retained context (including tools and empty next-turn template): {tokens} / {c.capacity} tokens.\n'
                f'Reply allowance: {c.reserve}; remaining input budget: {remaining} tokens.\n'
                'New message text, metadata, notes and scratchpads also use that input budget.')
    control = c.discord_control
    if control is None:
        return 'Operator connections are unavailable in this session.'
    from marionette.interfaces.operator_status import probe
    discord = probe(control.address) if control.address else None
    lines = ['Terminal: attached',
             'Discord: ' + (discord['discord'] if discord else 'unavailable')]
    if command == 'status':
        health = 'unavailable'
        try:
            with c.api.opener.open(c.api.address + '/health', timeout=2) as response:
                health = 'online' if json.loads(response.read(4096)).get('status') == 'ok' else 'unhealthy'
        except (OSError, ValueError, http.client.HTTPException):
            pass
        policy = c.discord_access.policy() if c.discord_access else {}
        lines = [f'Model: {health}', f'Uptime: {int(time.monotonic() - c.started_at)} seconds',
                 'General Discord DMs: ' + ('ON' if policy.get('allow_other_dms') else 'OFF') +
                 f"; allowed exceptions: {len(policy.get('allowed', []))}; blocked: {len(policy.get('blocked', []))}", *lines]
    return '\n'.join(lines)
