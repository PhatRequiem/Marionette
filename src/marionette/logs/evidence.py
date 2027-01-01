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
from marionette.persistence.migrations import schema_version

MAX_EVENTS = 256
MAX_BYTES = 1024 * 1024
MAX_DATASHEET = 128 * 1024
MAX_STATUS = 16 * 1024


def records(db: sqlite3.Connection, session: str, identifier: str) -> list[dict]:
    """Bound each source before decoding, including protected copies."""
    version = schema_version(db)
    scope = 'WHERE session_id=? AND message_id=?'
    if version >= 5:
        # Ignore presentation chunks before applying the evidence budget.
        scope += " AND (event_type IS NULL OR event_type <> 'reasoning_delta')"
    sql = ("SELECT id, recorded_at, stream, length(raw) AS bytes, 0 AS truncated, raw, "
           f"'events' AS origin FROM events {scope}")
    args = [session, identifier]
    if version >= 2:
        sql += (" UNION ALL SELECT event_id, recorded_at, stream, length(raw), truncated, raw, "
                f"'error_evidence' FROM error_evidence {scope}")
        args += [session, identifier]
    # Never materialize an oversized BLOB in Python.
    sql = ("SELECT id, recorded_at, stream, bytes, truncated, "
           "CASE WHEN bytes<=? THEN raw ELSE NULL END AS raw, origin "
           f"FROM ({sql}) ORDER BY id LIMIT ?")
    rows = []
    size = 0
    for row in db.execute(sql, [MAX_BYTES, *args, MAX_EVENTS + 1]):
        size += row['bytes']
        if size > MAX_BYTES or len(rows) == MAX_EVENTS:
            raise ValueError('Message evidence exceeds query limits.')
        item = dict(row)
        item['raw'] = row['raw'].decode('utf-8', errors='replace')
        rows.append(item)
    return rows


def merge(rows: list[dict]) -> list[dict]:
    """Prefer a complete event, but reject conflicting full copies with the same ID."""
    events = {}
    for row in rows:
        old = events.get(row['id'])
        if old is None or (old['truncated'] and not row['truncated']):
            events[row['id']] = row
        elif not old['truncated'] and not row['truncated']:
            if any(old[key] != row[key] for key in ('raw', 'recorded_at', 'stream')):
                raise ValueError('Conflicting copies of an event.')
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
        scopes = db.execute('SELECT DISTINCT conversation_id FROM messages WHERE session_id=? AND message_id=?',
                            (session, identifier)).fetchall()
        if not identifier or not scopes:
            return None
        if {row[0] for row in scopes} != {conversation}:
            raise ValueError('Message is outside the bound conversation scope.')
        saved = records(db, session, identifier)

    limitations = []
    if live:
        from marionette.persistence.ram_logs import read_live
        found = read_live(database, session, 'message', 0, message_id=identifier)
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
