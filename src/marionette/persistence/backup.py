"""Consistent SQLite backups and portable SQL export of committed records."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from typing import TextIO

from marionette.persistence.database import open_read
from marionette.persistence.migrations import schema_version


def backup(path: str | Path, destination: str | Path) -> None:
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


def export_literal(value: str | bytes | int | float | None) -> str:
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


def export_sql(db: sqlite3.Connection, output: TextIO) -> None:
    """Keep one read transaction open across the entire multi-table dump."""
    db.execute('BEGIN')
    db.create_function('quote', 1, export_literal)
    for statement in db.iterdump():
        print(statement, file=output)
    print(f'PRAGMA user_version={schema_version(db)};', file=output)
