"""Current working notes in the conversation database, bound to one identity."""
from datetime import datetime
import sqlite3

from marionette.persistence.database import Store, now


class ScratchpadStore:
    def __init__(self, store: Store, session: str, scope: str, owner_uuid: str):
        self.db = store.db
        self.generation = store.generation
        self.session = session
        self.key = (scope, owner_uuid)

    def load(self) -> list[sqlite3.Row]:
        rows = self.db.execute(
            'SELECT section,content,updated_at FROM scratchpads WHERE scope=? AND owner_uuid=?',
            self.key).fetchall()
        for row in rows:
            if not isinstance(row['updated_at'], str) or datetime.fromisoformat(row['updated_at']).tzinfo is None:
                raise ValueError('Invalid scratchpad timestamp.')
        return rows

    def save(self, section: str, content: str, message_id: str | None, expected: str | None) -> str | None:
        """Commit a replacement before publishing it to the model or the in-memory snapshot."""
        if not message_id:
            raise ValueError('A scratchpad edit needs a current message.')
        key = (*self.key, section)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT generation FROM memory_epoch').fetchone()[0] != self.generation:
                raise ValueError('Memory was reset. This scratchpad is no longer available.')
            row = self.db.execute(
                'SELECT updated_at FROM scratchpads WHERE scope=? AND owner_uuid=? AND section=?', key).fetchone()
            if (row[0] if row else None) != expected:
                raise ValueError('Scratchpad changed outside this session. Stop editing and reopen chat.')
            if not content:
                self.db.execute('DELETE FROM scratchpads WHERE scope=? AND owner_uuid=? AND section=?', key)
                return None
            stamp = now()
            self.db.execute(
                'INSERT INTO scratchpads(scope,owner_uuid,section,content,updated_at,session_id,message_id) '
                'VALUES (?,?,?,?,?,?,?) ON CONFLICT(scope,owner_uuid,section) DO UPDATE SET '
                'content=excluded.content, updated_at=excluded.updated_at, '
                'session_id=excluded.session_id, message_id=excluded.message_id',
                (*key, content, stamp, self.session, message_id))
            return stamp
