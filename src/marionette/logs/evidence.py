"""Fetch scoped, bounded diagnostic evidence from SQLite, recorder RAM and local probes."""
from contextlib import closing
import json
from pathlib import Path
import re
import socket
import sqlite3
import time

from marionette import paths
from marionette.logs.diagnostics import message_id as validate_id
from marionette.persistence.database import open_read
from marionette.persistence.log_metadata import DISCORD, PREFIXES
from marionette.persistence.migrations import schema_version

MAX_EVENTS = 256
MAX_BYTES = 1024 * 1024
MAX_DATASHEET = 128 * 1024
MAX_STATUS = 16 * 1024


_TYPES = {
    'processing': {'processing_start', 'processing_end', 'prompt_budget', 'model_usage',
                   'tool_identity', 'tool_summary', 'tool_result_summary', 'reply_completed'},
    'delivery': {'discord_delivery_end', 'discord_chunk_sent', 'discord_local_response',
                 'discord_delivered', 'discord_turn_failed', 'discord_turn_started'},
    'errors': {'message_failed', 'model_request_failed', 'tool_call_failed', 'cache_preparation_failed',
               'message_interrupted', 'model_request_interrupted', 'tool_call_interrupted',
               'tool_result_summary', 'discord_turn_failed', 'discord_chunk_failed',
               'bridge_failed', 'client_error'},
}


def _unindexed_type(stream: str, prefix: bytes) -> str | None:
    """Recognize legacy and unindexed envelopes without parsing transcript contents."""
    text = prefix.decode('utf-8', errors='replace')
    if stream == 'discord':
        if text.lstrip().startswith('{'):
            return None
        title = text.partition(' ')[2].partition(' {')[0]
        if title.startswith('Discord turn failed;'):
            return 'discord_turn_failed'
        if title == 'Discord turn started.':
            return 'discord_turn_started'
        return DISCORD.get(title)
    match = re.match(r'Client: \[message [^\]]+\] (?:\[request \d+\] )?(?:\[tool \d+\] )?(.*)', text)
    if not match:
        return None
    body = match[1]
    if body.startswith('========== MESSAGE START | processing'):
        return 'processing_start'
    if body.startswith('========== MESSAGE END | processing'):
        return 'processing_end'
    if body.startswith('Discord local request failed:'):
        return 'bridge_failed'
    if body.startswith('Client error:'):
        return 'client_error'
    return next((kind for label, kind in PREFIXES.items() if body.startswith(label)), None)


def records(db: sqlite3.Connection, session: str, identifier: str, *, lookup: str | None = None) -> list[dict]:
    """Select relevant IDs first, then inspect both copies of each selected event."""
    if lookup is not None and (not isinstance(lookup, str) or lookup not in _TYPES):
        raise ValueError('Invalid message lookup.')
    version = schema_version(db)
    sources = [('events', 'id', '0')]
    if version >= 2:
        sources.append(('error_evidence', 'event_id', 'truncated'))
    scope = 'WHERE session_id=? AND message_id=?'
    kind = 'event_type' if version >= 5 else 'NULL'
    ids = set()
    for table, key, _ in sources:
        sql = (f'SELECT {key}, stream, {kind}, CASE WHEN {kind} IS NULL THEN substr(raw,1,256) END '
               f'FROM {table} {scope}')
        if lookup == 'delivery':
            sql += " AND stream='discord'"
        elif lookup == 'processing':
            sql += " AND stream='diagnostic'"
        if lookup:
            sql += f" AND ({kind} IS NULL OR {kind} IN ({','.join('?' for _ in _TYPES[lookup])}))"
        for event, stream, event_type, prefix in db.execute(sql, (session, identifier, *_TYPES.get(lookup, ()))):
            if event_type is None:
                event_type = _unindexed_type(stream, prefix)
            if event_type == 'reasoning_delta' or (lookup and event_type not in _TYPES[lookup]):
                continue
            ids.add(event)
            if len(ids) > MAX_EVENTS:
                raise ValueError('Message evidence exceeds query limits.')
    if not ids:
        return []
    rows = {}
    size = 0
    for table, key, truncated in sources:
        sql = (f'SELECT {key} AS id, recorded_at, stream, length(raw) AS bytes, {truncated} AS truncated, '
               f"CASE WHEN length(raw)<=? THEN raw END AS raw, '{table}' AS origin "
               f"FROM {table} {scope} AND {key} IN ({','.join('?' for _ in ids)})")
        for row in db.execute(sql, (MAX_BYTES, session, identifier, *ids)):
            if row['raw'] is None:
                raise ValueError('Message evidence exceeds query limits.')
            if old := rows.get(row['id']):
                _check_copy(old, row)
                continue  # Original rows are read first.
            size += row['bytes']
            if size > MAX_BYTES:
                raise ValueError('Message evidence exceeds query limits.')
            rows[row['id']] = dict(row)
    for item in rows.values():
        item['raw'] = item['raw'].decode('utf-8', errors='replace')
    return [rows[key] for key in sorted(rows)]


def _check_copy(old, row) -> None:
    if not old['truncated'] and not row['truncated']:
        if any(old[key] != row[key] for key in ('raw', 'recorded_at', 'stream')):
            raise ValueError('Conflicting copies of an event.')


def merge(rows: list[dict]) -> list[dict]:
    """Prefer a complete event, but reject conflicting full copies with the same ID."""
    events = {}
    for row in rows:
        old = events.get(row['id'])
        if old is None or (old['truncated'] and not row['truncated']):
            events[row['id']] = row
        else:
            _check_copy(old, row)
    if len(events) > MAX_EVENTS or sum(len(row['raw'].encode()) for row in events.values()) > MAX_BYTES:
        raise ValueError('Merged evidence exceeds query limits.')
    return [events[key] for key in sorted(events)]


def _previous_message(db: sqlite3.Connection, session: str, conversation: str,
                      before_message_id: str | None) -> str | None:
    if not before_message_id:
        raise ValueError('previous_message requires an operator-supplied triggering message ID.')
    validate_id(before_message_id)
    scope = "FROM messages WHERE session_id=? AND conversation_id=? AND role='user' AND kind='input'"
    anchors = db.execute(f'SELECT id {scope} AND message_id=?',
                         (session, conversation, before_message_id)).fetchall()
    if len(anchors) != 1:
        raise ValueError('Triggering message is missing or ambiguous in this scope.')
    row = db.execute(f'SELECT message_id {scope} AND id<? ORDER BY id DESC LIMIT 1',
                     (session, conversation, anchors[0][0])).fetchone()
    return row[0] if row else None


def message_evidence(form: dict, *, database: str | Path, session: str, conversation: str,
                     before_message_id: str | None, live: bool) -> tuple[str, list[dict], list[str]] | None:
    """Resolve the message in a read transaction, then check the reset boundary across sources."""
    with closing(open_read(database)) as db:
        deadline = time.monotonic() + 2
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        db.execute('BEGIN')
        generation = None
        if schema_version(db) >= 4:
            generation = db.execute('SELECT generation FROM memory_epoch').fetchone()[0]
        if form['target'] == 'previous_message':
            identifier = _previous_message(db, session, conversation, before_message_id)
        else:
            identifier = form['message_id']
        scopes = db.execute("SELECT conversation_id, sum(role='user' AND kind='input') FROM messages "
                            "WHERE session_id=? AND message_id=? GROUP BY conversation_id",
                            (session, identifier)).fetchall()
        if not identifier or not scopes:
            return None
        if {row[0] for row in scopes} != {conversation}:
            raise ValueError('Message is outside the bound conversation scope.')
        if scopes[0][1] > 1:
            raise ValueError('Repeated message input is ambiguous.')
        saved = records(db, session, identifier, lookup=form['lookup'])

    limitations = []
    if live and form['lookup'] != 'delivery':
        from marionette.persistence.ram_logs import read_live
        found = read_live(database, session, 'message', 0, message_id=identifier, lookup=form['lookup'])
        if found:
            payload = json.loads(found[1])
            if payload.get('generation') != generation:
                raise ValueError('Memory reset during query; retry.')
            if payload.get('error'):
                raise ValueError(payload['error'])
            saved.extend(payload['events'])
        else:
            limitations.append('Live message evidence unavailable; only saved records inspected.')

    # Reopen after reading RAM to detect a reset outside the original SQLite snapshot.
    with closing(open_read(database)) as db:
        if generation is not None and db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != generation:
            raise ValueError('Memory reset during query; retry.')
    return identifier, merge(saved), limitations


def setup(path: str | Path) -> dict:
    """Read only the marked section of the dated startup sheet."""
    from marionette.setup_datasheet import START, END
    try:
        with Path(path).open('rb') as stream:
            raw = stream.read(MAX_DATASHEET + 1)
    except FileNotFoundError:
        # A fresh checkout has no startup evidence. A missing operator archive is an error.
        if Path(path) != paths.datasheet_path() or Path(path).is_symlink():
            raise
        return {'observed_at': None, 'startup_status': 'unknown', 'fields': []}
    if len(raw) > MAX_DATASHEET:
        raise ValueError('Setup datasheet exceeds limit.')
    text = raw.decode()
    if text.count(START) != 1 or text.count(END) != 1:
        raise ValueError('Invalid datasheet markers.')
    if text.index(END) < text.index(START):
        raise ValueError('Datasheet markers are out of order.')
    block = text.split(START, 1)[1].split(END, 1)[0]
    fields = []
    for line in block.splitlines():
        parts = line.split('|')
        if len(parts) == 5 and parts[0] == parts[-1] == '':
            name, value, source = (cell.strip() for cell in parts[1:4])
            if name == 'Runtime version':
                name = 'llama.cpp runtime version'
            if name not in ('Fact', '---'):
                fields.append({'name': name, 'value': value, 'source': source})
    stamp = re.search(r'Updated \(UTC\): (\S+)', block)
    state = re.search(r'Startup status: \*\*(\w+)\*\*', block)
    return {'observed_at': stamp[1] if stamp else None,
            'startup_status': state[1] if state else 'unknown', 'fields': fields}


def current(socket_path: str | Path | None) -> dict:
    """A missing local probe leaves live observations unknown."""
    unknown = {'model_server': 'unknown', 'discord': 'unknown', 'tools': None, 'processing': 'unknown'}
    if not socket_path:
        return unknown
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(socket_path))
            client.sendall(b'{"query":"status"}\n')
            with client.makefile('rb') as stream:
                raw = stream.readline(MAX_STATUS + 1)
            if len(raw) > MAX_STATUS:
                raise ValueError('Status result exceeds limit.')
            reply = json.loads(raw)
            if reply.get('type') == 'operator_status':
                return reply['data']
    except (OSError, ValueError):
        pass
    return unknown
