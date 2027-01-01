"""SQLite connections and transactions shared by the chat and recorders."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from marionette.logs.diagnostics import message_id as validate_message_id
from marionette.persistence import log_metadata, migrations, retention

LOCK_TIMEOUT = 10


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def event_message_id(stream: str, raw: bytes) -> str | None:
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


def open_read(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=LOCK_TIMEOUT)
    connection.row_factory = sqlite3.Row
    if not 1 <= migrations.schema_version(connection) <= migrations.SCHEMA_VERSION:
        connection.close()
        raise ValueError('Unsupported log database version.')
    return connection


class Store:
    def __init__(self, path: str | Path | None):
        if path is None:
            # SQLite is used as a RAM data structure; no database/WAL files exist.
            self.db = sqlite3.connect(':memory:', check_same_thread=False)
            self.db.execute('PRAGMA temp_store=MEMORY')
        else:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            self.db = sqlite3.connect(path, timeout=LOCK_TIMEOUT)
        self.db.row_factory = sqlite3.Row
        try:
            migrations.initialize(self.db)
            self.generation = self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0]
        except BaseException:
            self.db.close()
            raise

    def accept_generation(self, generation: str, stream: str) -> bool:
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != generation:
                return False
            self.generation = generation
            if stream in ('ram', 'terminal'):
                self.db.execute(f'UPDATE memory_epoch SET {stream}_ack=?', (generation,))
        return True

    def reset_memory(self, session: str, generation: str) -> None:
        """Keep the live session and ID allocator; erase all prior payloads atomically."""
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if not self.db.execute('SELECT 1 FROM sessions WHERE id=?', (session,)).fetchone():
                raise ValueError('Unknown active session.')
            for table in ('failure_events', 'failures', 'error_evidence', 'recent_diagnostics',
                          'events', 'diagnostic_batches', 'messages', 'scratchpads'):
                self.db.execute('DELETE FROM ' + table)
            self.db.execute('DELETE FROM sessions WHERE id<>?', (session,))
            self.db.execute('UPDATE sessions SET started_at=?,ended_at=NULL WHERE id=?', (now(), session))
            self.db.execute("UPDATE memory_epoch SET generation=?,ram_ack='',terminal_ack=''", (generation,))
        self.generation = generation

    def close(self) -> None:
        self.db.close()

    def start(self) -> str:
        session = str(uuid.uuid4())
        with self.db:
            self.db.execute('INSERT INTO sessions VALUES (?, ?, NULL)', (session, now()))
        return session

    def end(self, session: str) -> None:
        with self.db:
            self.db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (now(), session))
            self.db.execute("UPDATE failures SET state='incomplete' WHERE session_id=? AND state='collecting'", (session,))

    def event(self, session: str, stream: str, raw: bytes, category: str = 'both') -> int | None:
        identifier = event_message_id(stream, raw)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != self.generation:
                return None  # A pre-reset producer must cross its explicit stream boundary.
            policy = self.db.execute('SELECT * FROM retention_state WHERE id=1').fetchone()
            event_id, stamp = policy['next_event'], now()
            self.db.execute('UPDATE retention_state SET next_event=next_event+1 WHERE id=1')
            batch = retention.batch_for(self.db, len(raw), policy) if stream == 'diagnostic' else None
            self.db.execute(
                'INSERT INTO events(id,session_id,recorded_at,stream,category,message_id,raw,batch_id) '
                'VALUES (?,?,?,?,?,?,?,?)', (event_id, session, stamp, stream, category, identifier, raw, batch))
            log_metadata.populate(self.db, 'events', event_id, stream, raw)
            retention.retain(self.db, (event_id, session, stamp, stream, category, identifier, raw), policy)
            if stream == 'diagnostic':
                retention.prune(self.db, policy)
        return event_id

    def message(self, session: str, identifier: str, conversation: str, identity: dict | None,
                source: str, sender: str | None, role: str, kind: str, content: str, status: str) -> None:
        with self.db:
            self.db.execute(
                'INSERT INTO messages(session_id,message_id,conversation_id,contact_uuid,source,sender_id,'
                'recorded_at,role,kind,content,status) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (session, identifier, conversation, (identity or {}).get('contact_uuid'), source,
                 sender, now(), role, kind, content, status))
