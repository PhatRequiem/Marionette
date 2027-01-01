"""Complete an owner-authorized reset across SQLite and private files.

SQLite's generation is the commit point. Before it changes no personal files
are touched. Afterwards a durable receipt lets startup finish the same plan.
The receipt contains no old payloads, filenames or executable deletion paths.
"""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

from marionette.memory.contacts import ContactProfiles, reset_profiles
from marionette.memory.reset_files import FileConflict, memory_files
from marionette.memory.soul import Soul
from marionette.persistence.database import open_read
from marionette.skills.validation import reset_plan

PENDING = '.memory-reset.json'
CONFLICT = 'Memory reset state changed. Inspect the private data directory before continuing.'


def _sync(directory: Path) -> None:
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(root: Path, path: Path, data: dict, *, exclusive: bool = False) -> None:
    """Durably publish a receipt or update the existing session descriptor."""
    fd, name = tempfile.mkstemp(dir=root, prefix='.reset-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(name, path)  # Never replace an earlier pending operation.
        else:
            os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    _sync(path.parent)


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _identity(profiles: ContactProfiles, soul: Soul) -> str:
    if json.loads(profiles.path.read_text()) != profiles.data:
        raise ValueError(CONFLICT)
    owner = reset_profiles(profiles)['profiles'][0]
    return _digest([owner['uuid'], owner['linked_accounts'], soul.read()['uuid']])


def _fingerprint(root: Path, path: Path) -> str:
    info = path.lstat()
    if path.resolve(strict=True) != path or path.is_mount():
        raise ValueError(CONFLICT)
    # Removing children changes directory timestamps, but not the directory ID.
    key = [str(path.relative_to(root)), info.st_dev, info.st_ino, info.st_mode]
    if not path.is_dir():
        key.extend((info.st_size, info.st_ctime_ns))
    return _digest(key)


def _targets(root: Path, database: Path, skills: bool, *, recovering=False) -> dict[Path, str]:
    paths = memory_files(root, database, live=not recovering)
    if skills:
        paths.extend(reset_plan(root/'skills', database, recovering=recovering))
    return {path: _fingerprint(root, path) for path in paths}


def _generation(receipt: dict) -> str:
    # Bind the committed generation to the exact scope and approved file set.
    body = {k: v for k, v in receipt.items() if k != 'generation'}
    return str(uuid.uuid5(uuid.UUID(receipt['nonce']), _digest(body)))


def _epoch(database: Path, session: str, *, recovering=False) -> str:
    # Verify the database on disk, even if a live handle is still open.
    with closing(open_read(database)) as db:
        latest = db.execute('SELECT id, ended_at FROM sessions ORDER BY rowid DESC LIMIT 1').fetchone()
        if not latest or latest[0] != session or (not recovering and latest[1] is not None):
            raise ValueError(CONFLICT)
        return db.execute('SELECT generation FROM memory_epoch').fetchone()[0]


def plan(root, database, profiles, soul, session, previous, skills):
    if os.path.lexists(root/PENDING):
        raise ValueError('An interrupted reset requires a restart.')
    targets = _targets(root, database, skills)
    if _epoch(database, session) != previous:
        raise ValueError(CONFLICT)
    receipt = {
        'nonce': str(uuid.uuid4()), 'session': session, 'previous': previous,
        'skills': skills, 'identity': _identity(profiles, soul),
        'profiles': _fingerprint(root, profiles.path), 'soul': _fingerprint(root, soul.path),
        'targets': sorted(targets.values()),
    }
    receipt['generation'] = _generation(receipt)
    return receipt


def validate(root, database, profiles, soul, receipt, *, recovering=False, committed=True):
    """A restart may find missing targets and already blank identities."""
    targets = _targets(root, database, receipt['skills'], recovering=recovering)
    epoch = receipt['generation'] if committed else receipt['previous']
    if _epoch(database, receipt['session'], recovering=recovering) != epoch:
        raise ValueError(CONFLICT)
    approved = set(receipt['targets'])
    if (not set(targets.values()) <= approved or (not recovering and len(targets) != len(approved))
            or _identity(profiles, soul) != receipt['identity']):
        raise ValueError(CONFLICT)
    if _fingerprint(root, profiles.path) != receipt['profiles']:
        clean = reset_profiles(profiles)
        owner = profiles.profiles[0]
        clean['profiles'][0].update(created_at=owner['created_at'], updated_at=owner['updated_at'])
        if not recovering or clean != profiles.data:
            raise ValueError(CONFLICT)
    if _fingerprint(root, soul.path) != receipt['soul']:
        state = soul.read()
        revision = {'content': '', 'name': '', 'source': 'memory reset',
                    'created_at': state['revisions'][0]['created_at']}
        if not recovering or state != {'schema_version': 2, 'uuid': state['uuid'], 'revisions': [revision]}:
            raise ValueError(CONFLICT)
    return targets


def apply_files(root, database, profiles, soul, receipt, *, recovering=False):
    """Only remove remaining validated targets. Never enumerate and sweep."""
    targets = validate(root, database, profiles, soul, receipt, recovering=recovering)
    soul_id = soul.read()['uuid']
    # Stage only clean replacements, outside the directories checked by the
    # planner. A crash must not leave an unknown partial file inside them.
    profiles.data = reset_profiles(profiles)
    profiles.save(staging=root)
    _sync(profiles.path.parent)
    soul.write({'schema_version': 2, 'uuid': soul_id,
                'revisions': [soul.revision('', 'memory reset', '')]}, staging=root)
    _sync(soul.path.parent)
    for path, expected in targets.items():
        if _fingerprint(root, path) != expected:
            raise ValueError(CONFLICT)
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()
        _sync(path.parent)


def complete(root: Path, receipt: dict) -> None:
    path = root/PENDING
    if path.is_symlink() or not path.is_file() or json.loads(path.read_text()) != receipt:
        raise ValueError(CONFLICT)
    path.unlink()
    _sync(root)


def recover(root: Path, database: Path) -> str:
    """Called under the launcher and Discord locks before starting a session."""
    marker = root/PENDING
    if (marker.is_symlink() or not marker.is_file() or marker.stat().st_nlink != 1
            or root.resolve() != root or database != root/'conversations/marionette.sqlite3'
            or database.resolve() != database):
        raise ValueError(CONFLICT)
    record = json.loads(marker.read_text())
    if (not isinstance(record, dict) or set(record) !=
            {'nonce', 'generation', 'session', 'previous', 'skills', 'identity', 'profiles', 'soul', 'targets'}
            or type(record['skills']) is not bool or not isinstance(record['targets'], list)):
        raise ValueError(CONFLICT)
    expected = _generation(record)
    if expected != record['generation']:
        raise ValueError(CONFLICT)
    memory_files(root, database, live=False)
    epoch = _epoch(database, record['session'], recovering=True)
    if epoch == record['previous']:
        # Interrupted before SQLite committed. All personal files are original.
        complete(root, record)
        return 'Interrupted memory reset did not commit. Previous memory retained.'
    if epoch != expected:
        raise ValueError(CONFLICT)

    # Constructors can initialize missing identities or migrate old formats.
    # Refuse these cases before calling either constructor.
    contacts, soul = root/'contacts/profiles.json', root/'soul/profile.json'
    for path in (contacts, soul):
        if json.loads(path.read_text()).get('schema_version') != 2:
            raise ValueError(CONFLICT)
    apply_files(root, database, ContactProfiles(contacts), Soul(soul), record, recovering=True)
    complete(root, record)
    return 'Interrupted memory reset completed before starting chat.'


if __name__ == '__main__':
    from marionette import paths
    try:
        data = paths.data_dir()
        folder = data/'discord'
        if folder.is_symlink():
            raise ValueError(CONFLICT)
        folder.mkdir(mode=0o700, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(folder/'.connection.lock', flags, 0o600)
        with os.fdopen(fd, 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(recover(data, Path(os.environ['MARIONETTE_LOG_DB'])))
    except FileConflict as error:
        raise SystemExit(f'Memory reset recovery blocked. {error} See docs/reset-memory.md.') from None
    except (ValueError, AttributeError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        raise SystemExit(f'Memory reset recovery blocked ({type(error).__name__}). '
                         'Check the data directory and docs/reset-memory.md before restarting.') from None
