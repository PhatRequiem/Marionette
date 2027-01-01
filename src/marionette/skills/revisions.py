"""Construct and publish skill revisions under the existing turn lock."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import tempfile
import uuid

from marionette.skills.validation import (
    CONTENT_LIMIT, DESCRIPTION_LIMIT, parse, render, safe_path, validate_keywords, validate_text,
)


def fingerprint(skill: dict) -> str:
    return hashlib.sha256(render(skill).encode()).hexdigest()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.skill-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _edited_content(action: str, body: str, args: dict) -> str:
    if action == 'edit' and set(args) == {'content'}:
        return args['content']
    if action != 'patch' or set(args) != {'old_text', 'new_text'}:
        raise ValueError('Edit with content or patch with old_text and new_text.')
    old, new = args['old_text'], args['new_text']
    if (not isinstance(old, str) or not old.strip() or not isinstance(new, str)
            or body.find(old) < 0 or body.find(old) != body.rfind(old)):
        raise ValueError('Patch must match exactly one span.')
    return body.replace(old, new, 1)


def prepare(action: str, name: str, previous: dict | None, foundation: dict | None,
            source: str, args: dict) -> dict:
    """Reject conflicts and stale edits before touching any snapshot."""
    now = datetime.now(timezone.utc).isoformat()
    if previous and previous.get('name_conflict'):
        raise ValueError('Learned skill conflicts with a new foundation. Operator reconciliation required.')
    keywords = validate_keywords(args.pop('keywords', previous['keywords'] if previous else []))
    if action == 'create':
        if previous:
            raise ValueError('Skill already exists. Read before editing.')
        if set(args) != {'content', 'description'}:
            raise ValueError('Create requires description and content with optional keywords.')
        meta = dict(uuid=str(uuid.uuid4()), schema='1', origin='learned', created_at=now)
        revision = 1
        content = args['content']
        description = args['description']
    else:
        if not previous:
            raise ValueError('Read an existing skill before editing.')
        meta = previous['metadata'].copy()
        revision = args.pop('revision', None)
        if type(revision) is not int or revision != int(meta['revision']):
            raise ValueError('Missing or stale revision. Read the current skill first.')
        if previous.get('base_changed'):
            raise ValueError('Foundation changed. Operator reconciliation required.')
        revision += 1
        if foundation is not None:
            meta.update(origin='override', base=fingerprint(foundation))
            meta.setdefault('created_at', now)
        description = args.pop('description', previous['description'])
        content = _edited_content(action, previous['content'], args)
    meta.update(updated_at=now, source=validate_text(source, 128), revision=str(revision))
    return dict(name=name, metadata=meta, keywords=keywords,
                description=validate_text(description, DESCRIPTION_LIMIT),
                content=validate_text(content, CONTENT_LIMIT, True))


def publish(root: Path, skill: dict, previous: dict | None) -> dict:
    """Archive before replacement. A retry can reuse an identical archive."""
    name, meta = skill['name'], skill['metadata']
    section = 'overrides' if meta['origin'] == 'override' else 'learned'
    path = safe_path(root, section, name, 'SKILL.md')
    revision = int(meta['revision'])
    if previous:
        if all(previous[k] == skill[k] for k in ('description', 'content', 'keywords')):
            return dict(name=name, revision=revision - 1, changed=False)
        archive = safe_path(root, 'revisions', name, f'{revision - 1}.md')
        if archive.exists():
            if parse(archive, name) != previous:
                raise ValueError('Conflicting revision history. Operator review required.')
        else:
            atomic_write(archive, render(previous))
    atomic_write(path, render(skill))
    return dict(name=name, revision=revision, changed=True)


def archived(root: Path, current: dict, revision: int) -> dict:
    """Read one verified snapshot from the active owner's revision chain."""
    name = current['name']
    if current.get('name_conflict'):
        raise ValueError('Conflicting skill names. Operator reconciliation required.')
    if type(revision) is not int or not 1 <= revision < int(current['metadata']['revision']):
        raise ValueError('Choose a previous revision.')
    snapshot = parse(safe_path(root, 'revisions', name, f'{revision}.md'), name)
    meta = snapshot['metadata']
    if (not isinstance(meta, dict) or meta.get('uuid') != current['metadata']['uuid']
            or meta.get('revision') != str(revision) or meta.get('schema') != '1'):
        raise ValueError('Revision belongs to a different skill or snapshot.')
    return snapshot
