"""Local conversation/event storage and operator export, backup, and live views.

Scoped model retrieval lives in logs/query.py and logs/tool.py. Saved history is not
automatically restored into model context. Raw output is a BLOB;
formatting belongs to the viewers, not the stored evidence.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import sys
import time
import uuid

from marionette.logs.diagnostics import message_id as validate_message_id
from marionette.persistence import log_metadata, retention

SCHEMA = '''
CREATE TABLE sessions (id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE events (
 id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
 recorded_at TEXT NOT NULL, stream TEXT NOT NULL, category TEXT NOT NULL,
 message_id TEXT, raw BLOB NOT NULL);
CREATE INDEX events_session ON events(session_id, id);
CREATE INDEX events_message ON events(session_id, message_id, id);
CREATE TABLE messages (
 id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
 message_id TEXT NOT NULL, conversation_id TEXT NOT NULL, contact_uuid TEXT,
 source TEXT NOT NULL, sender_id TEXT, recorded_at TEXT NOT NULL,
 role TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX messages_conversation ON messages(session_id, conversation_id, id);
CREATE INDEX messages_contact ON messages(contact_uuid, recorded_at);
PRAGMA user_version=1;
'''


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def event_message_id(stream, raw):
    """Read correlation metadata only from the stream's record envelope."""
    try:
        if stream == 'diagnostic':
            match = re.match(rb'^Client: \[message ([^\]\r\n]+)\] ', raw)
            identifier = match[1].decode('ascii') if match else None
        elif stream == 'discord':
            payload = raw
            if not raw.lstrip().startswith(b'{'):
                match = re.fullmatch(rb'\d{4}-\d{2}-\d{2}T\S+ [^{\r\n]+ (\{[^\r\n]*\})\s*', raw)
                if not match:
                    return None
                payload = match[1]
            fields = json.loads(payload)
            identifier = fields.get('log_message_id') if isinstance(fields, dict) else None
        else:
            return None  # Terminal output is presentation, not a metadata envelope.
        return validate_message_id(identifier) if identifier is not None else None
    except (ValueError, UnicodeError):
        return None  # Preserve malformed/unknown bytes without assigning an ID.


def open_read(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    if connection.execute('PRAGMA user_version').fetchone()[0] not in (1, 2, 3, 4, 5):
        connection.close()
        raise ValueError('Unsupported log database version.')
    return connection


class Store:
    def __init__(self, path):
        if path is None:
            # SQLite is used as a RAM data structure; no database/WAL files exist.
            self.db = sqlite3.connect(':memory:', check_same_thread=False)
            self.db.execute('PRAGMA temp_store=MEMORY')
        else:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1, 2, 3, 4, 5):
            self.db.close()
            raise ValueError('Unsupported log database version; original left unchanged.')
        if version == 0:
            if self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                self.db.close()
                raise ValueError('Unrecognized database; original left unchanged.')
            self.db.executescript(SCHEMA)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA foreign_keys=ON')
        try:
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 1:
                    retention.migrate(self.db)
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 2:
                    columns = {row[1] for row in self.db.execute('PRAGMA table_info(messages)')}
                    if 'person_uuid' in columns:
                        self.db.execute('ALTER TABLE messages RENAME COLUMN person_uuid TO contact_uuid')
                    self.db.execute('DROP INDEX IF EXISTS messages_person')
                    self.db.execute('CREATE INDEX IF NOT EXISTS messages_contact ON messages(contact_uuid, recorded_at)')
                    self.db.execute('PRAGMA user_version=3')
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 3:
                    self.db.execute("CREATE TABLE memory_epoch (id INTEGER PRIMARY KEY CHECK(id=1), generation TEXT NOT NULL, ram_ack TEXT NOT NULL, terminal_ack TEXT NOT NULL)")
                    self.db.execute("INSERT INTO memory_epoch VALUES (1,'','','')")
                    self.db.execute('PRAGMA user_version=4')
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 4:
                    log_metadata.migrate(self.db)
        except BaseException:
            self.db.close()
            raise

        self.generation = self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0]

    def accept_generation(self, generation, stream):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != generation:
                return False
            self.generation = generation
            if stream in ('ram', 'terminal'):
                self.db.execute(f'UPDATE memory_epoch SET {stream}_ack=?', (generation,))
        return True

    def reset_memory(self, session, generation):
        """Keep the live session and ID allocator; erase all prior payloads atomically."""
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if not self.db.execute('SELECT 1 FROM sessions WHERE id=?', (session,)).fetchone():
                raise ValueError('Unknown active session.')
            for table in ('failure_events', 'failures', 'error_evidence', 'recent_diagnostics',
                          'events', 'diagnostic_batches', 'messages'):
                self.db.execute('DELETE FROM ' + table)
            self.db.execute('DELETE FROM sessions WHERE id<>?', (session,))
            self.db.execute('UPDATE sessions SET started_at=?,ended_at=NULL WHERE id=?', (now(),session))
            self.db.execute("UPDATE memory_epoch SET generation=?,ram_ack='',terminal_ack=''", (generation,))
        self.generation = generation

    def close(self):
        self.db.close()

    def start(self):
        session = str(uuid.uuid4())
        with self.db:
            self.db.execute('INSERT INTO sessions VALUES (?, ?, NULL)', (session, now()))
        return session

    def end(self, session):
        with self.db:
            self.db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (now(), session))
            self.db.execute("UPDATE failures SET state='incomplete' WHERE session_id=? AND state='collecting'", (session,))

    def event(self, session, stream, raw, category='both'):
        identifier = event_message_id(stream, raw)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != self.generation:
                return None  # A pre-reset producer must cross its explicit stream boundary.
            policy = self.db.execute('SELECT * FROM retention_state WHERE id=1').fetchone()
            event_id, stamp = policy['next_event'], now()
            self.db.execute('UPDATE retention_state SET next_event=next_event+1 WHERE id=1')
            batch = retention.batch_for(self.db, len(raw), policy) if stream == 'diagnostic' else None
            self.db.execute('INSERT INTO events(id,session_id,recorded_at,stream,category,message_id,raw,batch_id) VALUES (?,?,?,?,?,?,?,?)',
                            (event_id, session, stamp, stream, category, identifier, raw, batch))
            log_metadata.populate(self.db, 'events', event_id, stream, raw)
            retention.retain(self.db, (event_id,session,stamp,stream,category,identifier,raw), policy)
            if stream == 'diagnostic':
                retention.prune(self.db, policy)
        return event_id

    def message(self, session, identifier, conversation, identity, source, sender, role, kind, content, status):
        with self.db:
            self.db.execute('''INSERT INTO messages(session_id,message_id,conversation_id,contact_uuid,
                source,sender_id,recorded_at,role,kind,content,status) VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (session, identifier, conversation, (identity or {}).get('contact_uuid'), source,
                 sender, now(), role, kind, content, status))


def render_event(row, view):
    if view == 'reasoning':
        return (json.dumps({'message_id': row['message_id'], 'time': row['recorded_at'],
                            'kind': row['event_type'], 'raw': row['raw'].decode('utf-8', errors='replace')}) + '\n').encode()
    if view in ('server', 'model'):
        from marionette.logs.router import format_event
        return format_event(row['id'], row['recorded_at'],
                            b'Discord: ' + row['raw'] if row['stream'] == 'discord' else row['raw'])
    return row['raw']


def records(db, session, view, after=0):
    stream = 'diagnostic' if view in ('server', 'model', 'reasoning') else view
    query = 'SELECT * FROM events WHERE session_id=? AND stream=? AND id>?'
    args = [session, stream, after]
    if view == 'reasoning':
        if db.execute('PRAGMA user_version').fetchone()[0] < 5:
            return []
        query += " AND event_type IN ('tool_summary','tool_result_summary','reasoning_delta','processing_start','processing_end','sender_identity')"
    elif stream == 'diagnostic':
        query += ' AND category IN (?,?)'
        args += [view, 'both']
    return db.execute(query + ' ORDER BY id LIMIT 256', args).fetchall()


def view_log(path, session, view, output, follow=False, owner_pid=None):
    with closing(open_read(path)) as db:
        if not db.execute('SELECT 1 FROM sessions WHERE id=?', (session,)).fetchone():
            raise ValueError('Unknown session ID.')
        last = 0
        discord_last = 0
        draining = not follow
        while True:
            # Discord allocates IDs on disk while diagnostics reserve ID blocks
            # in RAM. A separate cursor prevents either stream skipping the other.
            discord_rows = []
            if view == 'server':
                discord_rows = db.execute("SELECT * FROM events WHERE session_id=? AND stream='discord' AND id>? ORDER BY id LIMIT 256",
                                          (session, discord_last)).fetchall()
                for row in discord_rows:
                    discord_last = row['id']
                    if not row['raw'].lstrip().startswith(b'{'):  # Chat transcripts already appear in main chat.
                        output.write(render_event(row, view))
                output.flush()
            live = None
            if view in ('server', 'model', 'reasoning'):
                from marionette.persistence.ram_logs import read_live
                live = read_live(path, session, view, last)
            if live is not None:
                last, payload = live
                output.write(payload)
                output.flush()
                if not follow:
                    if payload or discord_rows:
                        continue
                    return
                if payload:
                    continue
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
            ended = db.execute('SELECT ended_at FROM sessions WHERE id=?', (session,)).fetchone()[0]
            if owner_pid is not None:
                try:
                    os.kill(owner_pid, 0)
                except ProcessLookupError:
                    ended = True
            if ended:
                # Re-read until empty: events may have committed after the first read.
                draining = True
                continue
            time.sleep(.1)


def capture(path, session, stream):
    # The producer owns Ctrl+C shutdown. Drain its pipe through EOF, including
    # final disconnect/exit records, instead of interrupting the recorder too.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if stream == 'diagnostic':
        from marionette.persistence.ram_logs import capture as capture_ram
        return capture_ram(path, session)
    with closing(Store(path)) as store:
        from marionette.persistence.reset_boundary import BoundaryReader
        boundary = BoundaryReader()
        def process(raw):
            for generation, payload in boundary.feed(raw):
                if generation is not None:
                    store.accept_generation(generation, stream)
                elif payload:
                    store.event(session, stream, payload)
                    sys.stdout.buffer.write(payload)
                    sys.stdout.buffer.flush()
        if stream == 'terminal':
            while raw := os.read(sys.stdin.fileno(), 65536):
                process(raw)
        else:
            for raw in sys.stdin.buffer:
                process(raw)
        if boundary.pending:
            store.event(session, stream, boundary.pending)
            sys.stdout.buffer.write(boundary.pending)
            sys.stdout.buffer.flush()


def backup(path, destination):
    # SQLite backup includes committed WAL data; copying only the live .db would not.
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with closing(open_read(path)) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed.')
    except BaseException:
        Path(destination).unlink(missing_ok=True)
        raise


def export_literal(value):
    """Lossless quote() for the export connection used by sqlite3.iterdump()."""
    if value is None:
        return 'NULL'
    if isinstance(value, bytes):
        return f"X'{value.hex()}'"
    if isinstance(value, str):
        # SQLite's quote() stops at NUL. Text readers may also normalize CRLF.
        if '\0' in value or '\r' in value:
            return f"CAST(X'{value.encode('utf-8').hex()}' AS TEXT)"
        return "'" + value.replace("'", "''") + "'"
    return str(value)  # SQLite numeric values


def main():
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
    end = sub.add_parser('end'); end.add_argument('session')
    capture_parser = sub.add_parser('capture')
    capture_parser.add_argument('session'); capture_parser.add_argument('stream', choices=['diagnostic', 'terminal', 'discord'])
    view = sub.add_parser('view'); view.add_argument('session')
    view.add_argument('view', choices=['server', 'model', 'reasoning', 'discord', 'terminal'])
    view.add_argument('--follow', action='store_true')
    view.add_argument('--owner-pid', type=int)
    sub.add_parser('export', help='Portable SQLite SQL dump with exact BLOB bytes and schema')
    copy = sub.add_parser('backup'); copy.add_argument('destination')
    args = parser.parse_args()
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
        with closing(open_read(args.database)) as db:
            if args.command in ('retention', 'errors', 'error'):
                db.execute('BEGIN')
            if args.command == 'retention':
                policy = dict(db.execute('SELECT * FROM retention_state').fetchone())
                policy['diagnostic_bytes'] = db.execute('SELECT coalesce(sum(bytes),0) FROM diagnostic_batches').fetchone()[0]
                policy['retained_evidence_bytes'] = db.execute('SELECT coalesce(sum(length(raw)),0) FROM error_evidence').fetchone()[0]
                policy['recent_context_bytes'] = db.execute('SELECT coalesce(sum(length(raw)),0) FROM recent_diagnostics').fetchone()[0]
                from marionette.persistence.ram_logs import read_live
                live = read_live(args.database, None, 'status', 0)
                policy['live_ram'] = json.loads(live[1]) if live else None
                print(json.dumps(policy))
            elif args.command == 'errors':
                for row in db.execute('SELECT * FROM failures ORDER BY recorded_at DESC,last_error DESC'):
                    print(json.dumps(dict(row)))
            elif args.command == 'error':
                failure = db.execute('SELECT * FROM failures WHERE id=?', (args.failure_id,)).fetchone()
                if failure is None:
                    raise ValueError('Unknown retained failure ID.')
                print(json.dumps(dict(failure)), flush=True)
                from marionette.logs.router import format_event
                for row in db.execute('SELECT e.*,f.relation FROM error_evidence e JOIN failure_events f USING(event_id) WHERE failure_id=? ORDER BY event_id', (args.failure_id,)):
                    print(f"Evidence {row['event_id']} | {row['relation']} | truncated={bool(row['truncated'])} | original_bytes={row['original_bytes']}", flush=True)
                    sys.stdout.buffer.write(format_event(row['event_id'], row['recorded_at'], row['raw']))
                    sys.stdout.buffer.flush()
            elif args.command == 'sessions':
                for row in db.execute('SELECT * FROM sessions ORDER BY started_at'):
                    print(json.dumps(dict(row)))
            else:
                # A read transaction gives the dump a consistent multi-table snapshot.
                db.execute('BEGIN')
                db.create_function('quote', 1, export_literal)
                for statement in db.iterdump():
                    print(statement)
                print(f"PRAGMA user_version={db.execute('PRAGMA user_version').fetchone()[0]};")


def cli():
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(f'Log storage failed: {error}')
