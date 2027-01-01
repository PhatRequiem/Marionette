"""Create and upgrade the conversation schema on writable connections only."""
import sqlite3

from marionette.persistence import log_metadata, retention

SCHEMA_VERSION = 6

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


def schema_version(db: sqlite3.Connection) -> int:
    return db.execute('PRAGMA user_version').fetchone()[0]


def _migrate_contacts(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute('PRAGMA table_info(messages)')}
    if 'person_uuid' in columns:
        db.execute('ALTER TABLE messages RENAME COLUMN person_uuid TO contact_uuid')
    db.execute('DROP INDEX IF EXISTS messages_person')
    db.execute('CREATE INDEX IF NOT EXISTS messages_contact ON messages(contact_uuid, recorded_at)')
    db.execute('PRAGMA user_version=3')


def _migrate_reset_boundary(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE memory_epoch (id INTEGER PRIMARY KEY CHECK(id=1), "
               "generation TEXT NOT NULL, ram_ack TEXT NOT NULL, terminal_ack TEXT NOT NULL)")
    db.execute("INSERT INTO memory_epoch VALUES (1,'','','')")
    db.execute('PRAGMA user_version=4')


def _migrate_scratchpads(db: sqlite3.Connection) -> None:
    # Start empty. Earlier scratchpads existed only in a running chat.
    db.execute("""CREATE TABLE scratchpads (
        scope TEXT NOT NULL CHECK(scope IN ('personal', 'contact')),
        owner_uuid TEXT NOT NULL,
        section TEXT NOT NULL CHECK(section IN ('focus', 'working_space', 'intentions')),
        content TEXT NOT NULL, updated_at TEXT NOT NULL,
        session_id TEXT NOT NULL REFERENCES sessions(id), message_id TEXT NOT NULL,
        PRIMARY KEY(scope, owner_uuid, section))""")
    db.execute('PRAGMA user_version=6')


def initialize(db: sqlite3.Connection) -> None:
    """Reject unknown databases before changing their journal or schema."""
    version = schema_version(db)
    if not 0 <= version <= SCHEMA_VERSION:
        raise ValueError('Unsupported log database version; original left unchanged.')
    if version == 0:
        if db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
            raise ValueError('Unrecognized database; original left unchanged.')
        db.executescript(SCHEMA)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.execute('PRAGMA foreign_keys=ON')
    # Another writer may have upgraded the database while we waited for the lock.
    with db:
        db.execute('BEGIN IMMEDIATE')
        if schema_version(db) == 1:
            retention.migrate(db)
        if schema_version(db) == 2:
            _migrate_contacts(db)
        if schema_version(db) == 3:
            _migrate_reset_boundary(db)
        if schema_version(db) == 4:
            log_metadata.migrate(db)
        if schema_version(db) == 5:
            _migrate_scratchpads(db)
