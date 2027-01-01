"""Prepare sender data, then publish one registry selection on the shared API."""
from typing import TYPE_CHECKING

from marionette.chat.permissions import require_owner
from marionette.logs import diagnostics
from marionette.tools import registry

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation


def scratchpads_for(conversation: 'Conversation', owner_uuid: str, *, scope: str = 'contact'):
    from marionette.memory.scratchpad_storage import ScratchpadStore
    from marionette.memory.scratchpads import Scratchpads
    key = (scope, owner_uuid)
    if key not in conversation.scratchpads:
        storage = None
        if conversation.store is not None:
            storage = ScratchpadStore(conversation.store, conversation.session_id, scope, owner_uuid)
        conversation.scratchpads[key] = Scratchpads(storage)
    return conversation.scratchpads[key]


def _supply_notes(conversation, identity):
    from marionette.memory.contact_notes import LIMIT
    content = conversation.contact_notes.current(identity)
    identity['contact_notes'] = {'content': content, 'characters': len(content), 'character_limit': LIMIT}
    diagnostics.log(f"Contact notes supplied: contact_uuid={identity['contact_uuid']}; "
                    f"characters={len(content)}; limit={LIMIT}.")
    return content


def _add_guidance(conversation, identity, message, owner):
    from marionette.chat.turn_clock import clock_context
    request_identity = dict(identity, clock=clock_context(message, identity.get('timezone')))
    # Only use the preceding input in this fitted conversation, never its profile metadata.
    previous = next((entry['content'].partition('\n\nMessage:\n')[2]
                     for entry in reversed(conversation.history) if entry['role'] == 'user'), '')
    guidance = conversation.skills.turn_guidance(message, previous_message=previous)
    if guidance:
        request_identity['foundational_skills'] = guidance
        for excerpt in guidance:
            diagnostics.log('Automatic skill guidance: ' + excerpt['name'])
    if owner:
        matches = conversation.skills.private_matches(message, owner=owner)
        if matches:
            request_identity['private_skill_matches'] = matches
    return request_identity


def _publish(api, selection):
    if isinstance(getattr(api, 'selection', None), registry.Selection):
        api.selection = selection
    else:
        # Lightweight transports have no model adapter or exclusion state.
        api.tools = selection.effective


def clear(conversation):
    conversation.api.system_prompt = None
    _publish(conversation.api, registry.Selection())


def bind_turn(conversation: 'Conversation', identity: dict | None, identifier: str | None,
              *, count_only: bool = False, message: str = '') -> dict | None:
    """Prepare a fresh snapshot after joining the previous preparation worker."""
    api = conversation.api
    if not hasattr(api, 'tools') and conversation.contact_notes is None and conversation.soul is None:
        # The standalone Discord transport has no model tools or Qwen dependencies.
        return identity
    try:
        ctx = _context(conversation, identity, identifier, count_only, message)
        selection = registry.select(ctx)
        # The shared identity is visible even when editing it is unavailable.
        api.system_prompt = conversation.soul.prompt(ctx.soul) if ctx.soul is not None else None
    except Exception:
        # A failed sender switch must not leave the previous sender's tools active.
        clear(conversation)
        raise
    _publish(api, selection)
    diagnostics.log('Callable tools: ' + ', '.join(t.name for t in selection.effective))
    return ctx.request_identity


def _context(conversation, identity, identifier, count_only, message):
    try:
        require_owner(identity, conversation.profiles)
        owner = True
    except PermissionError:
        owner = False

    notes = None
    if conversation.contact_notes is not None and not count_only:
        if identity is None:
            raise ValueError('Contact notes require a resolved sender identity.')
        notes = _supply_notes(conversation, identity)
    profile = conversation.soul.read() if conversation.soul is not None else None
    soul = profile['revisions'][-1] if profile is not None else None
    pads = personal = None
    request_identity = identity
    if identity is not None:
        pads = scratchpads_for(conversation, identity['contact_uuid'])
        if any(pads.contents.values()):
            request_identity = dict(identity, scratchpads=pads.read())
        if profile is not None:
            personal = scratchpads_for(conversation, profile['uuid'], scope='personal')
            if any(personal.contents.values()):
                request_identity = dict(request_identity, personal_scratchpads=personal.read())
        if conversation.skills is not None and message and not count_only:
            request_identity = _add_guidance(conversation, request_identity, message, owner)

    database = None
    if conversation.store is not None and conversation.session_id:
        database = conversation.store.db.execute('PRAGMA database_list').fetchone()[2]
    return registry.ToolContext(
        conversation=conversation, identity=identity, request_identity=request_identity, owner=owner,
        identifier=identifier, message=message, notes=notes, soul=soul, pads=pads,
        personal_pads=personal, database=database)


def release_browser(api):
    """Drop turn-local pages and private comparisons, keeping schemas for preparation."""
    for tool in registry.effective_tools(api):
        if tool.name == 'browser':
            tool.clear()
