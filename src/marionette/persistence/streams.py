"""Capture raw streams and follow their live or saved operator views."""
from collections.abc import Iterator
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import time
from typing import BinaryIO

from marionette.logs.router import format_event
from marionette.persistence.database import Store, open_read
from marionette.persistence.migrations import schema_version
from marionette.persistence.reset_boundary import BoundaryReader

DIAGNOSTIC_VIEWS = ('server', 'model', 'reasoning')


def render_event(row: sqlite3.Row, view: str) -> bytes:
    if view == 'reasoning':
        fields = {
            'message_id': row['message_id'], 'time': row['recorded_at'],
            'kind': row['event_type'], 'raw': row['raw'].decode('utf-8', errors='replace'),
        }
        return (json.dumps(fields) + '\n').encode()
    if view in ('server', 'model'):
        raw = b'Discord: ' + row['raw'] if row['stream'] == 'discord' else row['raw']
        return format_event(row['id'], row['recorded_at'], raw)
    return row['raw']


def records(db: sqlite3.Connection, session: str, view: str, after: int = 0) -> list[sqlite3.Row]:
    stream = 'diagnostic' if view in DIAGNOSTIC_VIEWS else view
    query = 'SELECT * FROM events WHERE session_id=? AND stream=? AND id>?'
    args = [session, stream, after]
    if view == 'reasoning':
        if schema_version(db) < 5:
            return []
        query += (" AND event_type IN ('tool_summary','tool_result_summary','reasoning_delta',"
                  "'processing_start','processing_end','sender_identity')")
    elif stream == 'diagnostic':
        query += ' AND category IN (?,?)'
        args += [view, 'both']
    return db.execute(query + ' ORDER BY id LIMIT 256', args).fetchall()


def _session_ended(db: sqlite3.Connection, session: str, owner_pid: int | None) -> bool:
    ended = db.execute('SELECT ended_at FROM sessions WHERE id=?', (session,)).fetchone()[0]
    if owner_pid is not None:
        try:
            os.kill(owner_pid, 0)
        except ProcessLookupError:
            return True
    return bool(ended)


def view_log(path: str | Path, session: str, view: str, output: BinaryIO,
             follow: bool = False, owner_pid: int | None = None) -> None:
    from marionette.persistence.ram_logs import read_live
    with closing(open_read(path)) as db:
        if not db.execute('SELECT 1 FROM sessions WHERE id=?', (session,)).fetchone():
            raise ValueError('Unknown session ID.')
        last = discord_last = 0
        draining = not follow
        while True:
            # Discord writes to disk while diagnostics reserve ID blocks in RAM.
            # A separate cursor prevents either stream skipping the other.
            discord_rows = []
            if view == 'server':
                discord_rows = records(db, session, 'discord', discord_last)
                for row in discord_rows:
                    discord_last = row['id']
                    if not row['raw'].lstrip().startswith(b'{'):  # The main terminal shows transcripts.
                        output.write(render_event(row, view))
                output.flush()
            live = read_live(path, session, view, last) if view in DIAGNOSTIC_VIEWS else None
            if live is not None:
                last, payload = live
                output.write(payload)
                output.flush()
                if not follow:
                    if payload or discord_rows:
                        continue
                    return
                if not payload:
                    time.sleep(.1)
                continue

            rows = records(db, session, view, last)
            for row in rows:
                output.write(render_event(row, view))
                last = row['id']
            output.flush()
            if rows or discord_rows:
                continue
            if draining:
                return
            if _session_ended(db, session, owner_pid):
                # Re-read until empty. Events may have committed after the first read.
                draining = True
                continue
            time.sleep(.1)


def _input_chunks(stream: str) -> Iterator[bytes]:
    if stream == 'terminal':
        while raw := os.read(sys.stdin.fileno(), 65536):
            yield raw
    else:
        yield from sys.stdin.buffer


def _payloads(store: Store, stream: str) -> Iterator[bytes]:
    """Pass reset markers to the store and preserve partial bytes at EOF."""
    boundary = BoundaryReader()
    for raw in _input_chunks(stream):
        for generation, payload in boundary.feed(raw):
            if generation is not None:
                store.accept_generation(generation, stream)
            elif payload:
                yield payload
    if boundary.pending:
        yield boundary.pending


def capture(path: str | Path, session: str, stream: str) -> None:
    # The producer handles Ctrl+C. Drain its pipe through the last exit records.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if stream == 'diagnostic':
        from marionette.persistence.ram_logs import capture as capture_ram
        return capture_ram(path, session)
    with closing(Store(path)) as store:
        for payload in _payloads(store, stream):
            store.event(session, stream, payload)
            sys.stdout.buffer.write(payload)
            sys.stdout.buffer.flush()
