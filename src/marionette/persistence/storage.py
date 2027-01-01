"""Local conversation/event storage and operator export, backup, and live views.

Scoped model retrieval lives in logs/query.py and logs/tool.py. Saved history is not
automatically restored into model context. Raw output is a BLOB;
formatting belongs to the viewers, not the stored evidence.
"""
import argparse
from contextlib import closing
import json
import sqlite3
import sys

from marionette.logs.router import format_event
from marionette.persistence.backup import backup, export_literal, export_sql
from marionette.persistence.database import Store, event_message_id, now, open_read
from marionette.persistence.migrations import SCHEMA
from marionette.persistence.streams import capture, records, render_event, view_log

# Preserve the original import surface for chat, recorders and operator scripts.
__all__ = [
    'Store', 'SCHEMA', 'now', 'event_message_id', 'open_read', 'backup', 'export_literal',
    'capture', 'records', 'render_event', 'view_log', 'main', 'cli',
]


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    sub.add_parser('start')
    sub.add_parser('sessions')
    sub.add_parser('retention', help='Diagnostic payload budget, batches, and protected evidence sizes')
    sub.add_parser('errors', help='List the latest retained failures')
    error = sub.add_parser('error', help='Read retained evidence for a failure')
    error.add_argument('failure_id', type=int)
    end = sub.add_parser('end')
    end.add_argument('session')
    capture_parser = sub.add_parser('capture')
    capture_parser.add_argument('session')
    capture_parser.add_argument('stream', choices=['diagnostic', 'terminal', 'discord'])
    view = sub.add_parser('view')
    view.add_argument('session')
    view.add_argument('view', choices=['server', 'model', 'reasoning', 'discord', 'terminal'])
    view.add_argument('--follow', action='store_true')
    view.add_argument('--owner-pid', type=int)
    sub.add_parser('export', help='Portable SQLite SQL dump with exact BLOB bytes and schema')
    copy = sub.add_parser('backup')
    copy.add_argument('destination')
    return parser.parse_args()


def _retention(db: sqlite3.Connection, path: str) -> dict:
    from marionette.persistence.ram_logs import read_live
    policy = dict(db.execute('SELECT * FROM retention_state').fetchone())
    policy['diagnostic_bytes'] = db.execute(
        'SELECT coalesce(sum(bytes),0) FROM diagnostic_batches').fetchone()[0]
    policy['retained_evidence_bytes'] = db.execute(
        'SELECT coalesce(sum(length(raw)),0) FROM error_evidence').fetchone()[0]
    policy['recent_context_bytes'] = db.execute(
        'SELECT coalesce(sum(length(raw)),0) FROM recent_diagnostics').fetchone()[0]
    live = read_live(path, None, 'status', 0)
    policy['live_ram'] = json.loads(live[1]) if live else None
    return policy


def _show_failure(db: sqlite3.Connection, failure_id: int) -> None:
    failure = db.execute('SELECT * FROM failures WHERE id=?', (failure_id,)).fetchone()
    if failure is None:
        raise ValueError('Unknown retained failure ID.')
    print(json.dumps(dict(failure)), flush=True)
    evidence = db.execute(
        'SELECT e.*, f.relation FROM error_evidence e JOIN failure_events f USING(event_id) '
        'WHERE failure_id=? ORDER BY event_id', (failure_id,))
    for row in evidence:
        print(f"Evidence {row['event_id']} | {row['relation']} | truncated={bool(row['truncated'])} | "
              f"original_bytes={row['original_bytes']}", flush=True)
        sys.stdout.buffer.write(format_event(row['event_id'], row['recorded_at'], row['raw']))
        sys.stdout.buffer.flush()


def _read_command(args: argparse.Namespace) -> None:
    with closing(open_read(args.database)) as db:
        if args.command in ('retention', 'errors', 'error'):
            db.execute('BEGIN')
        if args.command == 'retention':
            print(json.dumps(_retention(db, args.database)))
        elif args.command == 'errors':
            for row in db.execute('SELECT * FROM failures ORDER BY recorded_at DESC,last_error DESC'):
                print(json.dumps(dict(row)))
        elif args.command == 'error':
            _show_failure(db, args.failure_id)
        elif args.command == 'sessions':
            for row in db.execute('SELECT * FROM sessions ORDER BY started_at'):
                print(json.dumps(dict(row)))
        elif args.command == 'export':
            export_sql(db, sys.stdout)


def main() -> None:
    args = _arguments()
    if args.command in ('init', 'start', 'end'):
        with closing(Store(args.database)) as store:
            if args.command == 'start':
                print(store.start())
            elif args.command == 'end':
                store.end(args.session)
    elif args.command == 'capture':
        capture(args.database, args.session, args.stream)
    elif args.command == 'view':
        view_log(args.database, args.session, args.view, sys.stdout.buffer, args.follow, args.owner_pid)
    elif args.command == 'backup':
        backup(args.database, args.destination)
    else:
        _read_command(args)


def cli() -> None:
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(f'Log storage failed: {error}')
