"""Owner-only live memory reset, called under the conversation turn lock."""
import json
from pathlib import Path
import sys
import time

from marionette.logs import diagnostics
from marionette.memory import reset_recovery
from marionette.persistence.reset_boundary import marker
from marionette.tools import binding


def preflight(conversation, include_skills=False):
    root = conversation.profiles.path.parent.parent
    expected = (root/'contacts/profiles.json', root/'contact_notes', root/'soul/profile.json')
    if (conversation.profiles.path, conversation.contact_notes.directory, conversation.soul.path) != expected:
        raise ValueError('Reset requires the documented contact, notes, and soul paths.')
    if conversation.store is None or not conversation.session_id:
        raise ValueError('Reset requires a live conversation store.')
    if include_skills and (conversation.skills is None or conversation.skills.root != root/'skills'):
        raise ValueError('Combined reset requires the active private skills directory.')
    database = Path(conversation.store.db.execute('PRAGMA database_list').fetchone()[2])
    receipt = reset_recovery.plan(root, database, conversation.profiles, conversation.soul,
                                  conversation.session_id, conversation.epoch, include_skills)
    info = json.loads((root/'session/log-session.json').read_text())
    if (not isinstance(info, dict) or info.keys() - {'database', 'session', 'generation'}
            or info.get('database') != str(database)
            or info.get('session') != conversation.session_id
            or info.get('generation', '') != conversation.epoch):
        raise ValueError('Reset requires a matching live logging session.')
    return root, database, info, receipt


def _reset_context(conversation):
    owner = conversation.profiles.profiles[0]
    if conversation.terminal_profile and conversation.terminal_profile['uuid'] == owner['uuid']:
        conversation.terminal_profile = owner
        selected = conversation.profiles.resolve('terminal', owner['uuid'])
    else:
        # A Discord reset can remove a guest who is still at the terminal.
        conversation.terminal_profile = None
        selected = None
    conversation.histories.clear()
    for pads in conversation.scratchpads.values():
        pads.clear()
    conversation.scratchpads.clear()
    conversation.pending = None
    conversation.pending_key = None
    binding.bind_turn(conversation, selected, None, count_only=True)


def _cross_boundary(conversation, root, info, generation):
    conversation.epoch = generation
    info['generation'] = generation
    reset_recovery.publish(root, root/'session/log-session.json', info)
    # Ordered markers drain old pipe bytes before reopening capture for this epoch.
    diagnostics.write(marker(generation)+b'\n')
    sys.stdout.buffer.write(marker(generation)+b'\n')
    sys.stdout.buffer.flush()
    deadline = time.monotonic()+10
    while time.monotonic() < deadline:
        row = conversation.store.db.execute('SELECT ram_ack,terminal_ack FROM memory_epoch').fetchone()
        if tuple(row) == (generation, generation):
            return
        time.sleep(.025)
    raise RuntimeError('Reset capture boundary was not acknowledged.')


def reset_memory(conversation, *, include_skills=False):
    root, database, info, receipt = preflight(conversation, include_skills)
    generation = receipt['generation']
    binding.clear(conversation)
    conversation.api.prepare([])
    conversation.resetting = True
    try:
        reset_recovery.validate(root, database, conversation.profiles, conversation.soul, receipt,
                                committed=False)
        reset_recovery.publish(root, root/reset_recovery.PENDING, receipt, exclusive=True)
        conversation.store.reset_memory(conversation.session_id, generation)
        reset_recovery.apply_files(root, database, conversation.profiles, conversation.soul, receipt)
        _reset_context(conversation)
        _cross_boundary(conversation, root, info, generation)
        conversation.api.prepare([])
        reset_recovery.complete(root, receipt)
    except Exception as error:
        # Do not allow more turns, including already queued input, during recovery.
        conversation.shutdown_requested = True
        raise RuntimeError('Memory reset interrupted. Chat is stopping. Restart to check recovery.') from error
    conversation.resetting = False
    skills = ('Original skills restored. Personal skills and revisions removed.' if include_skills
              else 'Skills retained, including any personal details in them.')
    return 'Memory reset. Soul, contact notes, scratchpads and all chat histories cleared. Your owner profile and both permanent IDs were preserved. ' + skills
