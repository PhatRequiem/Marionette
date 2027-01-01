"""Authorize actions against the resolved sender and saved account mapping."""


def require_command(command, identity, conversation_id):
    """No command can target a different conversation or unresolved sender."""
    if (command != '/clear' or not identity or not identity.get('contact_uuid')
            or identity.get('source') not in ('terminal', 'discord')
            or not identity.get('sender_id')
            or conversation_id != identity['source'] + ':' + identity['sender_id']):
        raise PermissionError('Permission denied: you can only clear your own conversation.')


def is_owner_account(profiles, source, sender_id):
    """Check a saved account without registering an unknown sender."""
    if profiles is None or not sender_id or source not in ('terminal', 'discord'):
        return False
    try:
        resolved = profiles.resolve(source, sender_id)
    except (KeyError, ValueError):
        return False
    return resolved['contact_uuid'] == profiles.data['owner_uuid']


def require_owner(identity, profiles):
    """Recheck the source account even when the supplied contact UUID matches."""
    if (not identity or profiles is None or identity.get('contact_uuid') != profiles.data['owner_uuid']
            or not is_owner_account(profiles, identity.get('source'), identity.get('sender_id'))):
        raise PermissionError('Access Denied')
