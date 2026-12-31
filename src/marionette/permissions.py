"""Command authorization for the resolved sender's own conversation."""
import re


def other_notes_question(message):
    """Recognize a standalone scope question. Actual access is enforced by sender-bound tools."""
    text = ' '.join(message.casefold().replace('’', "'").split())
    return bool(re.fullmatch(
        r"(?:can|could|may) (?:you|we|i) (?:read|open|see|access|view) "
        r"(?:(?:another|a different) (?:contact|user|person)'s|someone else's|the owner's) "
        r"(?:(?:working|contact|private|personal) )?(?:notes|scratchpads?)[?.!]*", text))


def require_command(command, identity, conversation_id):
    """No command can target a different conversation or unresolved sender."""
    if (command != '/clear' or not identity or not identity.get('contact_uuid')
            or identity.get('source') not in ('terminal', 'discord')
            or not identity.get('sender_id')
            or conversation_id != identity['source'] + ':' + identity['sender_id']):
        raise PermissionError('Permission denied: you can only clear your own conversation.')


def require_reset(identity, profiles):
    if not identity or profiles is None or identity.get('contact_uuid') != profiles.data['owner_uuid']:
        raise PermissionError('Access Denied')
    try:
        resolved = profiles.resolve(identity['source'], identity['sender_id'])
    except (KeyError, ValueError):
        raise PermissionError('Access Denied') from None
    if resolved['contact_uuid'] != profiles.data['owner_uuid']:
        raise PermissionError('Access Denied')
