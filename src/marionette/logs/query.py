"""Bounded request-form handler shared by the operator CLI and Qwen-Agent adapter."""
import argparse
from collections.abc import Iterable
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

from marionette import paths
from marionette.logs import tool_failures
from marionette.logs.evidence import MAX_BYTES, MAX_EVENTS, current, merge, message_evidence, records, setup
from marionette.logs.interpretation import FIELD_MEANINGS, extract
from marionette.logs.request import MAX_REQUEST, MAX_RESULT, validate

# Existing operator and recorder imports stay available through this module.
__all__ = [
    'MAX_BYTES', 'MAX_EVENTS', 'MAX_RESULT', 'FIELD_MEANINGS', 'now', 'validate', 'records',
    'merge', 'extract', 'setup', 'current', 'handle', 'main',
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _setup_result(result: dict, datasheet: str | Path | None, *, model_turn: bool) -> None:
    data = setup(datasheet)
    result['data'] = data
    result['evidence'].append({'source': 'setup-datasheet.md', 'observed_at': data['observed_at']})
    result['limitations'].append('Recorded startup information, not current status.')
    if model_turn:
        # The dated operator sheet can describe the preceding sender.
        data['fields'] = [
            field for field in data['fields']
            if field['name'] not in ('Registered tools', 'Log access') and not field['name'].startswith('Tool: ')
        ]
        result['limitations'].append('Tool availability varies by turn. Use status/current for callable tools.')
    if not data['fields']:
        result['status'] = 'unavailable'
    elif data['startup_status'] != 'ready':
        result['status'] = 'partial'


def _status_result(result: dict, socket_path: str | Path | None, tool_names: Iterable[str] | None) -> None:
    data = current(socket_path)
    result['data'] = data
    if tool_names is not None:
        data['tools'] = sorted(tool_names)
        result['evidence'].append({'source': 'current turn tool registry', 'observed_at': result['queried_at']})
    if socket_path:
        from marionette.interfaces.operator_status import probe
        discord = probe(socket_path)
        if discord:
            data['discord'] = discord['discord']
            result['evidence'].append({'source': 'Discord status probe', 'observed_at': discord['observed_at']})
    if any(data.get(key) in (None, 'unknown') for key in ('model_server', 'discord', 'tools', 'processing')):
        result['status'] = 'partial'
    if data.get('observed_at'):
        result['evidence'].append({'source': 'local status probe', 'observed_at': data['observed_at']})
    result['limitations'] = [
        'Missing observations are unknown. Each observation has its own time.',
        'Startup records are never substituted for current status.',
    ]


def _message_result(result: dict, found: tuple[str, list[dict], list[str]] | None, conversation: str) -> None:
    if found is None:
        result.update(status='unavailable', limitations=['Message not found in the bound session/conversation.'])
        return
    identifier, rows, limitations = found
    lookup = result['lookup']
    data, evidence, notes = extract(lookup, rows, identifier, conversation)
    if lookup == 'errors':
        result['field_meanings'].update(tool_failures.meanings(data['tool_failures']))
    result.update(
        data=data, evidence=evidence, limitations=limitations + notes, message_id=identifier,
        message_id_meaning='Incoming user message ID anchoring this exchange, not the outgoing assistant reply ID.',
    )
    if not evidence:
        result['status'] = 'no_matches' if lookup == 'errors' else 'unavailable'
    elif data.get('outcome') in ('unknown', 'incomplete'):
        result['status'] = 'partial'


def handle(form: dict, *, database: str | Path | None = None, session: str | None = None,
           conversation: str | None = None, before_message_id: str | None = None,
           datasheet: str | Path | None = None, socket_path: str | Path | None = None,
           live: bool = True, tool_names: Iterable[str] | None = None) -> dict:
    """Accept only the request form from the caller. Scope and paths come from the adapter."""
    validate(form)
    lookup = form['lookup']
    result = {
        'lookup': lookup, 'status': 'ok', 'queried_at': now(), 'data': {}, 'evidence': [],
        'limitations': [], 'field_meanings': FIELD_MEANINGS[lookup].copy(),
    }
    if lookup == 'setup':
        _setup_result(result, datasheet, model_turn=tool_names is not None)
    elif lookup == 'status':
        _status_result(result, socket_path, tool_names)
    else:
        if not database or not session or not conversation:
            raise ValueError('Operator must bind database, session and conversation.')
        found = message_evidence(form, database=database, session=session, conversation=conversation,
                                 before_message_id=before_message_id, live=live)
        _message_result(result, found, conversation)
    if len(json.dumps(result, allow_nan=False).encode()) > MAX_RESULT:
        raise ValueError('Query result exceeds limit.')
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=paths.log_dir() / 'marionette.sqlite3')
    parser.add_argument('--session')
    parser.add_argument('--conversation')
    parser.add_argument('--before-message-id')
    parser.add_argument('--datasheet', type=Path, default=paths.datasheet_path())
    parser.add_argument('--socket', type=Path, default=paths.data_dir() / 'session/chat.sock')
    parser.add_argument('--saved-only', action='store_true')
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError('Request exceeds 4 KiB.')
        result = handle(json.loads(raw), database=args.database, session=args.session,
                        conversation=args.conversation, before_message_id=args.before_message_id,
                        datasheet=args.datasheet, socket_path=args.socket, live=not args.saved_only)
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        print(json.dumps({'status': 'error', 'error': str(error)}))
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0
