"""Bind sender-specific tools and context to the shared API before each turn."""
import os
from typing import TYPE_CHECKING

from marionette import paths
from marionette.chat.permissions import require_owner
from marionette.logs import diagnostics

if TYPE_CHECKING:
    from marionette.chat.conversation import Conversation


def bind_soul(conversation, identity):
    if conversation.soul is None:
        return
    # Every contact sees the shared identity. Only the resolved owner can change it.
    tool = conversation.soul.bind(conversation.api)
    conversation.api.tools = tuple(t for t in getattr(conversation.api, "tools", ()) if t.name != tool.name)
    try:
        require_owner(identity, conversation.profiles)
    except PermissionError:
        return
    conversation.api.tools += (tool,)


def bind_browser(conversation, identity, message=''):
    if not isinstance(getattr(conversation.api, 'tools', None), (tuple, list)):
        return
    conversation.api.tools = tuple(t for t in conversation.api.tools if t.name != 'browser')
    if not conversation.browser_mode:
        return
    from marionette.browser.tool import Browser
    try:
        require_owner(identity, conversation.profiles)
    except PermissionError:
        return
    history = (entry['content'] for entry in conversation.history if entry['role'] == 'user') if message else ()
    conversation.api.tools += (Browser(message, conversation.browser_mode, conversation.api.is_set,
                                       identity=identity, history=history),)


def _apply_write_limits(api, message):
    if not hasattr(api, 'excluded_tools'):
        return
    api.excluded_tools = set()
    if not message:
        return
    from marionette.memory.contact_notes import NoSaveRequested, UnsupportedNote, check_note_source
    try:
        check_note_source(message, {})
    except NoSaveRequested:
        from marionette.model.coordination import WRITE_TOOLS
        api.excluded_tools.update(WRITE_TOOLS)
    except UnsupportedNote:
        api.excluded_tools.add('update_contact_notes')


def _bind_notes(conversation, identity, message, count_only):
    if identity is None:
        raise ValueError('Contact notes require a resolved sender identity.')
    from marionette.memory.contact_notes import LIMIT, UpdateContactNotes
    content = None if count_only else conversation.contact_notes.current(identity)
    # turn() joins the previous worker before rebinding the current-contact tool.
    notes = UpdateContactNotes(conversation.contact_notes, identity, content, message=message)
    conversation.api.tools = tuple(
        t for t in getattr(conversation.api, 'tools', ()) if t.name != 'update_contact_notes'
    ) + (notes,)
    if not count_only:
        identity['contact_notes'] = {'content': content, 'characters': len(content),
                                     'character_limit': LIMIT}
        diagnostics.log(f"Contact notes supplied: contact_uuid={identity['contact_uuid']}; "
                        f"characters={len(content)}; limit={LIMIT}.")


def _add_guidance(conversation, identity, message):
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
    catalog = next((t for t in conversation.api.tools if t.name == 'list_skills'), None)
    if catalog and catalog.owner:
        matches = conversation.skills.private_matches(message, owner=catalog.owner)
        if matches:
            request_identity['private_skill_matches'] = matches
    return request_identity


def bind_turn(conversation: 'Conversation', identity: dict | None, identifier: str | None,
              *, count_only: bool = False, message: str = '') -> dict | None:
    """Refresh the sender's tools for generation or /context after preparation joins."""
    _apply_write_limits(conversation.api, message)
    if conversation.contact_notes is not None:
        _bind_notes(conversation, identity, message, count_only)
    bind_soul(conversation, identity)
    # Keep working data in the current request only. Never replay stale copies.
    request_identity = identity
    # Lightweight transports without a model tool registry need no Qwen-Agent imports.
    if identity is not None and hasattr(conversation.api, 'tools'):
        pads = bind_scratchpads(conversation, identity['contact_uuid'])
        if any(pads.contents.values()):
            request_identity = dict(identity, scratchpads=pads.read())
    bind_skills(conversation, identity, identifier, message)
    bind_log_query(conversation, identifier)

    if conversation.skills is not None and message and identity is not None and not count_only:
        request_identity = _add_guidance(conversation, request_identity, message)
    bind_browser(conversation, request_identity, message)
    return request_identity


def bind_skills(conversation, identity, identifier=None, message=''):
    if conversation.skills is not None:
        from marionette.skills.tools import bind
        bind(conversation.api, conversation.skills, identity, conversation.profiles, identifier, message)


def bind_scratchpads(conversation, contact_uuid):
    from marionette.memory.scratchpads import Scratchpads
    if contact_uuid not in conversation.scratchpads:
        conversation.scratchpads[contact_uuid] = Scratchpads()
    pads = conversation.scratchpads[contact_uuid]
    pads.bind(conversation.api)
    return pads


def bind_log_query(conversation, identifier=None):
    if conversation.store is None or not conversation.session_id:
        return
    from marionette.logs.tool import QueryLogs
    database = conversation.store.db.execute('PRAGMA database_list').fetchone()[2]
    if not database:
        return  # RAM-only test stores have no read-only database path.
    tool = QueryLogs(database=database, session=conversation.session_id,
                     conversation=conversation.key, before_message_id=identifier,
                     datasheet=paths.datasheet_path(),
                     socket_path=os.environ.get('MARIONETTE_SESSION_SOCKET'))
    conversation.api.tools = tuple(
        t for t in getattr(conversation.api, 'tools', ()) if t.name != tool.name
    ) + (tool,)
