"""Local procedural memory. One atomic Markdown snapshot per revision, serialized by the turn lock."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

FOUNDATIONS = Path(__file__).resolve().parents[2] / 'skills/foundational'
PAGE_SIZE = 25


def validate_name(name):
    if not isinstance(name, str) or len(name) > 64 or not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name):
        raise ValueError('Use 1–64 lowercase letters or digits separated by single hyphens.')
    return name


def validate_text(text, limit, multiline=False):
    if (not isinstance(text, str) or not text.strip() or len(text) > limit
            or any(not c.isprintable() and not (multiline and c in '\n\t') for c in text)):
        raise ValueError(f'Expected nonempty printable text up to {limit} characters.')
    return text.strip()


def validate_keywords(values):
    if not isinstance(values, list) or len(values) > 10:
        raise ValueError('Use a list of at most 10 keywords.')
    keywords = [' '.join(validate_text(value, 40).split()) for value in values]
    if len({key.casefold() for key in keywords}) != len(keywords):
        raise ValueError('Use distinct keywords.')
    return keywords


def search_score(skill, words):
    """Rank whole matches first, then sum the strongest match for each required word."""
    if not words:
        return 0
    name = skill['name']
    phrase = ' '.join(words)
    if phrase == name:
        return 4 * len(words) + 2
    keywords = [key.casefold() for key in skill['keywords']]
    if phrase in keywords:
        return 4 * len(words) + 1
    description = skill['description'].casefold()
    score = 0
    for word in words:
        if word in keywords:
            score += 4
        elif word in name:
            score += 3
        elif word in description:
            score += 2
        elif any(word in key for key in keywords):
            score += 1
        else:
            return None
    return score


def safe_path(root, *parts):
    path = root
    for part in ('', *parts):
        path = path / part
        if path.is_symlink():
            raise ValueError('Symbolic links are not allowed in skill storage.')
    return path


def atomic_write(path, text):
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


def render(skill):
    # JSON strings and flow mappings are YAML-compatible. Keep metadata string-valued.
    fields = {key: skill[key] for key in ('name', 'description', 'metadata')}
    if skill.get('keywords'):  # Preserve V1 snapshots and fingerprints when omitted.
        fields['keywords'] = skill['keywords']
    header = ''.join(f'{key}: {json.dumps(value, ensure_ascii=False)}\n' for key, value in fields.items())
    return f"---\n{header}---\n\n{skill['content']}\n"


def parse(path, name):
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError('Missing or oversized skill file.')
    raw = path.read_text(encoding='utf-8')
    header, separator, content = raw.partition('\n---\n')
    if not header.startswith('---\n') or not separator:
        raise ValueError('Invalid skill header.')
    fields = {}
    for line in header.splitlines()[1:]:
        key, _, value = line.partition(': ')
        fields[key] = json.loads(value)
    if fields.get('name') != name:
        raise ValueError('Skill name does not match its folder.')
    # The blank line and final newline added by render are outside the body budget.
    content = content.removeprefix('\n').removesuffix('\n')
    return dict(name=name, description=validate_text(fields.get('description'), 200),
                keywords=validate_keywords(fields.get('keywords', [])),
                content=validate_text(content, 6000, True), metadata=fields.get('metadata'))


class SkillLibrary:
    def __init__(self, data, foundations=FOUNDATIONS):
        self.root = Path(data) / 'skills'
        private = self.root.resolve()
        original = foundations.resolve()
        if private.is_relative_to(original) or original.is_relative_to(private):
            raise ValueError('Private skill storage must be separate from foundational skills.')
        self.base = {}
        for folder in foundations.iterdir():
            name = validate_name(folder.name)
            skill = parse(safe_path(foundations, name, 'SKILL.md'), name)
            skill['metadata'] = {'uuid': str(uuid.uuid5(uuid.NAMESPACE_URL, 'marionette:skill:' + name)),
                                 'origin': 'foundational', 'revision': '1', 'schema': '1'}
            self.base[name] = skill
        if not self.base or (foundations == FOUNDATIONS and len(self.base) < 16):
            raise ValueError('Incomplete foundational skill library. Restore the checkout.')

        # Public, trusted checkout content only. Personal text never enters the system prompt.
        self.index = '\n'.join(f"{name} — {self.base[name]['description']}"
                               for name in sorted(self.base)[:PAGE_SIZE])

    def read(self, name, *, owner=False):
        validate_name(name)
        base = self.base.get(name)
        if owner:
            # A future checkout may introduce a foundation with a previously personal name.
            learned = safe_path(self.root, 'learned', name, 'SKILL.md')
            path = learned if not base or learned.exists() else safe_path(self.root, 'overrides', name, 'SKILL.md')
            if path.exists():
                skill = parse(path, name)
                meta = skill['metadata']
                if (not isinstance(meta, dict) or meta.get('schema') != '1'
                        or not all(isinstance(v, str) for v in meta.values())
                        or not {'uuid', 'origin', 'created_at', 'revision'} <= meta.keys()
                        or not meta['revision'].isdecimal() or int(meta['revision']) < 1):
                    raise ValueError('Invalid personal skill metadata.')
                if base and path == learned:
                    skill['name_conflict'] = True
                elif base and meta.get('base') != self.fingerprint(name):
                    skill['base_changed'] = True
                return skill
        if not base:
            raise LookupError('Skill not found.')
        return base

    def fingerprint(self, name):
        return hashlib.sha256(render(self.base[name]).encode()).hexdigest()

    def _visible_skills(self, owner):
        names = set(self.base)
        if owner:
            directory = safe_path(self.root, 'learned')
            if directory.exists():
                for folder in directory.iterdir():
                    if safe_path(directory, folder.name, 'SKILL.md').is_file():
                        names.add(validate_name(folder.name))
        for name in sorted(names):
            yield self.read(name, owner=owner)

    def listing(self, *, owner=False, query='', page=1):
        if type(page) is not int or not 1 <= page <= 10**9 or not isinstance(query, str) or len(query) > 200:
            raise ValueError('Use a positive page number and a short search phrase.')
        matches = []
        offset = (page - 1) * PAGE_SIZE
        words = query.casefold().split()
        for skill in self._visible_skills(owner):
            name = skill['name']
            score = search_score(skill, words)
            if score is not None:
                item = dict(name=name, description=skill['description'])
                if skill.get('name_conflict'):
                    item['name_conflict'] = True
                matches.append((-score, name, item))
        matches.sort()
        end = offset + PAGE_SIZE
        return dict(skills=[item for _, _, item in matches[offset:end]],
                    next_page=page + 1 if len(matches) > end else None)

    def save(self, action, name, *, source, **args):
        validate_name(name)
        now = datetime.now(timezone.utc).isoformat()
        try:
            previous = self.read(name, owner=True)
        except LookupError:
            previous = None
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
            if name in self.base:
                meta.update(origin='override', base=self.fingerprint(name))
                meta.setdefault('created_at', now)
            description = args.pop('description', previous['description'])
            if action == 'edit' and set(args) == {'content'}:
                content = args['content']
            elif action == 'patch' and set(args) == {'old_text', 'new_text'}:
                old, new = args['old_text'], args['new_text']
                body = previous['content']
                if (not isinstance(old, str) or not old.strip() or not isinstance(new, str)
                        or body.find(old) < 0 or body.find(old) != body.rfind(old)):
                    raise ValueError('Patch must match exactly one span.')
                content = body.replace(old, new, 1)
            else:
                raise ValueError('Edit with content or patch with old_text and new_text.')
        meta.update(updated_at=now, source=validate_text(source, 128), revision=str(revision))
        skill = dict(name=name, metadata=meta, keywords=keywords, description=validate_text(description, 200),
                     content=validate_text(content, 6000, True))
        if action == 'create':
            for existing in self._visible_skills(owner=True):
                if existing['content'] == skill['content']:
                    raise ValueError(f"Duplicate blocked. Identical procedure already exists as {existing['name']}. "
                                     "No write. Stop and report the existing name.")
        path = safe_path(self.root, 'overrides' if name in self.base else 'learned', name, 'SKILL.md')
        if previous:
            if all(previous[k] == skill[k] for k in ('description', 'content', 'keywords')):
                return dict(name=name, revision=revision - 1, changed=False)
            archive = safe_path(self.root, 'revisions', name, f'{revision-1}.md')
            if archive.exists():
                if parse(archive, name) != previous:
                    raise ValueError('Conflicting revision history. Operator review required.')
            else:
                atomic_write(archive, render(previous))
        atomic_write(path, render(skill))
        return dict(name=name, revision=revision, changed=True)

    def restore(self, name, revision):
        """Offline operator recovery. Reapply an archived snapshot as a new revision."""
        current = self.read(name, owner=True)
        latest = int(current['metadata']['revision'])
        if type(revision) is not int or not 1 <= revision < latest:
            raise ValueError('Choose a previous revision.')
        snapshot = parse(safe_path(self.root, 'revisions', name, f'{revision}.md'), name)
        if snapshot['metadata'].get('uuid') != current['metadata']['uuid']:
            raise ValueError('Revision belongs to a different skill.')
        return self.save('edit', name, revision=latest, source=f'operator restore {revision}',
                         description=snapshot['description'], content=snapshot['content'], keywords=snapshot['keywords'])

    def check_reset(self, *, database=None):
        """Validate the entire deletion plan before either reset changes state."""
        root = safe_path(self.root)
        if database and Path(database).resolve().is_relative_to(root.resolve()):
            raise ValueError('Skill reset refused. The active database is inside skill storage.')
        if not root.exists():
            return []
        if not root.is_dir() or root.is_mount():
            raise ValueError('Reset requires a private skills directory.')
        plan = []
        for section in root.iterdir():
            if (section.name not in ('learned', 'overrides', 'revisions')
                    or section.is_symlink() or not section.is_dir() or section.is_mount()):
                raise ValueError('Unexpected directory or file in skill storage. Inspect before reset.')
            for folder in section.iterdir():
                name = validate_name(folder.name)
                if folder.is_symlink() or not folder.is_dir() or folder.is_mount():
                    raise ValueError('Unexpected entry in skill storage. Inspect before reset.')
                for path in folder.iterdir():
                    archive = section.name == 'revisions'
                    pattern = r'[1-9][0-9]*\.md' if archive else r'SKILL\.md'
                    if not re.fullmatch(pattern, path.name) or path.is_symlink() or not path.is_file():
                        raise ValueError('Unexpected skill file. Inspect before reset.')
                    meta = parse(path, name)['metadata']
                    origins = {'learned': {'learned'}, 'overrides': {'override'},
                               'revisions': {'foundational', 'learned', 'override'}}
                    if (not isinstance(meta, dict) or meta.get('schema') != '1'
                            or not all(isinstance(value, str) for value in meta.values())
                            or not meta.get('uuid') or meta.get('origin') not in origins[section.name]
                            or not meta.get('revision', '').isdecimal()
                            or (archive and meta['revision'] != path.stem)):
                        raise ValueError('Unrecognized skill metadata. Inspect before reset.')
                    plan.append(path)
                plan.append(folder)
            plan.append(section)
        return [*plan, root]

    def reset(self, *, database=None):
        # Never sweep unrelated files that appear after preflight.
        for path in self.check_reset(database=database):
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
