"""Bounded diagnostic request forms shared by the operator and model adapters."""
from marionette.logs.diagnostics import message_id as validate_id

MAX_REQUEST = 4 * 1024
MAX_RESULT = 64 * 1024
REQUIRED_FIELDS = {'lookup', 'target'}
ALLOWED_FIELDS = REQUIRED_FIELDS | {'message_id'}
MESSAGE_TARGETS = ('previous_message', 'message_id')
LOOKUP_TARGETS = {
    'setup': ('startup',),
    'status': ('current',),
    'processing': MESSAGE_TARGETS,
    'delivery': MESSAGE_TARGETS,
    'errors': MESSAGE_TARGETS,
}


def validate(form: object) -> None:
    """Reject scope overrides and unknown fields before reading any evidence."""
    if not isinstance(form, dict) or not REQUIRED_FIELDS <= form.keys() <= ALLOWED_FIELDS:
        raise ValueError('Use lookup and target; message_id is allowed only for a specific message.')
    lookup, target = form['lookup'], form['target']
    if not isinstance(lookup, str) or not isinstance(target, str):
        raise ValueError('lookup and target must be strings.')
    if target not in LOOKUP_TARGETS.get(lookup, ()):
        raise ValueError('Unsupported lookup/target combination.')
    if target == 'message_id':
        if not isinstance(form.get('message_id'), str):
            raise ValueError('message_id must be an existing message ID string.')
        validate_id(form['message_id'])
    elif 'message_id' in form:
        raise ValueError('message_id is only allowed with target message_id.')
