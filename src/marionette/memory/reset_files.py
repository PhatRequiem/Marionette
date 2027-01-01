"""Recognize private memory files before a reset changes any state."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat
import uuid

from marionette import paths
from marionette.memory.contact_notes import ContactNotes, split_notes
from marionette.memory.contacts import valid_name
from marionette.memory.soul import Soul
from marionette.persistence.migrations import schema_version

# A pending reset can still refer to a backup or export made before an upgrade.
# Recognize only the specific formats checked here, independently of writable opens.
_TABLES_V5 = {
    'sessions', 'messages', 'events', 'diagnostic_batches', 'retention_state',
    'failures', 'error_evidence', 'failure_events', 'recent_diagnostics',
    'memory_epoch', 'sqlite_sequence',
}
_BACKUP_TABLES = {5: _TABLES_V5, 6: _TABLES_V5 | {'scratchpads'}}


def _profile_backup(path: Path) -> bool:
    """Recognize the original registry saved by ContactProfiles during migration."""
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or type(data.get('version')) is not int
            or data['version'] != 1 or not isinstance(data.get('profiles'), list)):
        return False
    identifiers = set()
    for profile in data['profiles']:
        if not isinstance(profile, dict) or not valid_name(profile.get('name')):
            return False
        uid = profile.get('uuid')
        if not isinstance(uid, str) or str(uuid.UUID(uid)) != uid or uid in identifiers:
            return False
        account = profile.get('discord_id', '')
        if account is not None and not (isinstance(account, str) and account.isascii()
                                        and account.isdecimal() and 0 < int(account) < 2**64):
            return False
        identifiers.add(uid)
    active = json.loads(path.with_name('profiles.json').read_bytes())
    return (isinstance(active, dict) and data.get('owner_uuid') in identifiers
            and data['owner_uuid'] == active.get('owner_uuid'))


def _database_backup(path: Path) -> bool:
    # Inspect a standalone backup without creating a journal or WAL sidecars.
    uri = path.absolute().as_uri() + '?mode=ro&immutable=1'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        return tables == _BACKUP_TABLES.get(schema_version(db))


def _sql_export(path: Path) -> bool:
    """Check the exporter's framing and indexes without executing or loading a dump."""
    with path.open('rb') as stream:
        start = stream.read(256)
        stream.seek(max(0, path.stat().st_size - 4096))
        end = stream.read(4096)
    return (start.startswith(b'BEGIN TRANSACTION;\nCREATE TABLE diagnostic_batches (')
            and b'CREATE INDEX messages_conversation ON messages(session_id, conversation_id, id);' in end
            and b'CREATE INDEX evidence_message ON error_evidence(session_id,message_id,event_id);' in end
            and any(end.endswith(f'COMMIT;\nPRAGMA user_version={version};\n'.encode())
                    for version in _BACKUP_TABLES))


def _recognized(path: Path) -> bool:
    match path.parent.name, path.name:
        case 'contact_notes', name if name.endswith('.md'):
            # The reader checks the canonical UUID, size, encoding and text limits.
            content = ContactNotes(path.parent).read(path.stem)
            if content is None:
                return False
            heading, _ = split_notes(content)
            return valid_name(heading[2:])
        case 'contacts', 'profiles.v1.backup.json':
            return _profile_backup(path)
        case 'soul', 'export.json':
            return Soul.read_path(path)['uuid'] == Soul.read_path(path.with_name('profile.json'))['uuid']
        case 'conversations', 'backup.sqlite3':
            return _database_backup(path)
        case 'conversations', 'export.sql':
            return _sql_export(path)
        case _:
            return False


class FileConflict(ValueError):
    """Report only a fixed application folder name, never a private filename."""


def _directory(directory, required, keep, socket, mounts):
    if (not stat.S_ISDIR(directory.lstat().st_mode) or directory.is_mount()
            or any(point.is_relative_to(directory) for point in mounts)):
        raise ValueError
    files, empty_directories = [], []
    for path in directory.iterdir():
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or path.is_mount():
            raise ValueError
        if directory.name == 'conversations' and path.name in ('archive', 'exports'):
            # Operator-selected export names do not establish ownership.
            if not stat.S_ISDIR(info.st_mode) or any(path.iterdir()):
                raise ValueError
            empty_directories.append(path)
            continue
        expected = stat.S_ISSOCK if path == socket else stat.S_ISREG
        if info.st_nlink != 1 or not expected(info.st_mode):
            raise ValueError
        if path in keep:
            required.discard(path)
        else:
            files.append(path)

    # Check types first. Export validation also reads the active identity files.
    if any(p.parent == directory for p in required) or not all(_recognized(p) for p in files):
        raise ValueError
    return files + empty_directories


_INVALID = (OSError, ValueError, TypeError, RuntimeError, sqlite3.Error)


def _plan(root: Path, database: Path, live: bool) -> list[Path]:
    mounts = paths.mount_points()
    if root.resolve(strict=True) != root.absolute() or root.is_mount() or root in mounts:
        raise ValueError
    if database != root / 'conversations/marionette.sqlite3':
        raise ValueError
    folders = {path.name for path in root.iterdir()}
    # Startup migrates these directories. Their presence here is ambiguous.
    if folders.intersection({'identities', 'characters', 'self'}):
        raise ValueError

    descriptor = root / 'session/log-session.json'
    socket = root / 'session/chat.sock'
    required = {root / 'contacts/profiles.json', root / 'soul/profile.json', database}
    if live:
        required.add(descriptor)
    keep = required | {descriptor, socket, database.with_name(database.name + '-wal'),
                       database.with_name(database.name + '-shm')}
    targets = []
    for name in ('contacts', 'contact_notes', 'soul', 'conversations', 'session'):
        if name in folders:
            try:
                targets.extend(_directory(root / name, required, keep, socket, mounts))
            except _INVALID:
                raise FileConflict(f'Memory reset refused. Inspect {name}/ in the active data directory.') from None
    if required:
        raise ValueError
    return targets


def memory_files(root: Path, database: Path, *, live: bool = True) -> list[Path]:
    """Plan only recognized files and empty archive directories, without writing.

    Recovery may run after the launcher removed the session descriptor. The
    caller verifies identity and live session contents before applying the plan.
    """
    try:
        return _plan(root, database, live)
    except FileConflict:
        raise
    except _INVALID:
        # File paths, note text and parser errors can contain private data.
        raise ValueError('Memory reset refused. Inspect memory files and session paths before retrying.') from None
