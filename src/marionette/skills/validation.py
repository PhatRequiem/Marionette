"""Validate skill snapshots and prepare a complete, non-mutating reset plan."""
import json
from pathlib import Path
import re

from marionette import paths

DESCRIPTION_LIMIT = 200
CONTENT_LIMIT = 6000
KEYWORD_COUNT = 10
KEYWORD_LIMIT = 40

ORIGINS = {
    'learned': {'learned'},
    'overrides': {'override'},
    'revisions': {'foundational', 'learned', 'override'},
}


def validate_name(name: str) -> str:
    if not isinstance(name, str) or len(name) > 64 or not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name):
        raise ValueError('Use 1–64 lowercase letters or digits separated by single hyphens.')
    return name


def validate_text(text: str, limit: int, multiline: bool = False) -> str:
    if (not isinstance(text, str) or not text.strip() or len(text) > limit
            or any(not c.isprintable() and not (multiline and c in '\n\t') for c in text)):
        raise ValueError(f'Expected nonempty printable text up to {limit} characters.')
    return text.strip()


def validate_keywords(values: list[str]) -> list[str]:
    if not isinstance(values, list) or len(values) > KEYWORD_COUNT:
        raise ValueError(f'Use a list of at most {KEYWORD_COUNT} keywords.')
    keywords = [' '.join(validate_text(value, KEYWORD_LIMIT).split()) for value in values]
    if len({key.casefold() for key in keywords}) != len(keywords):
        raise ValueError('Use distinct keywords.')
    return keywords


def safe_path(root: Path, *parts: str) -> Path:
    path = root
    for part in ('', *parts):
        path = path / part
        if path.is_symlink():
            raise ValueError('Symbolic links are not allowed in skill storage.')
    return path


def render(skill: dict) -> str:
    # JSON strings and flow mappings are YAML-compatible. Keep metadata string-valued.
    fields = {key: skill[key] for key in ('name', 'description', 'metadata')}
    if skill.get('keywords'):  # Preserve V1 snapshots and fingerprints when omitted.
        fields['keywords'] = skill['keywords']
    header = ''.join(f'{key}: {json.dumps(value, ensure_ascii=False)}\n' for key, value in fields.items())
    return f"---\n{header}---\n\n{skill['content']}\n"


def parse(path: Path, name: str) -> dict:
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError('Missing or oversized skill file.')
    raw = path.read_text(encoding='utf-8')
    header, separator, content = raw.partition('\n---\n')
    if not header.startswith('---\n') or not separator:
        raise ValueError('Invalid skill header.')
    fields = {}
    for line in header.splitlines()[1:]:
        key, _, value = line.partition(': ')
        try:
            fields[key] = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid skill header.') from exc
    if fields.get('name') != name:
        raise ValueError('Skill name does not match its folder.')
    # The blank line and final newline added by render are outside the body budget.
    content = content.removeprefix('\n').removesuffix('\n')
    return dict(name=name, description=validate_text(fields.get('description'), DESCRIPTION_LIMIT),
                keywords=validate_keywords(fields.get('keywords', [])),
                content=validate_text(content, CONTENT_LIMIT, True), metadata=fields.get('metadata'))


def valid_metadata(meta: object, section: str) -> bool:
    """Shared snapshot invariants for private reads and reset preflight."""
    return (isinstance(meta, dict) and meta.get('schema') == '1'
            and all(isinstance(value, str) for value in meta.values())
            and bool(meta.get('uuid')) and meta.get('origin') in ORIGINS[section]
            and meta.get('revision', '').isdecimal() and int(meta['revision']) >= 1
            and (meta['origin'] == 'foundational' or bool(meta.get('created_at'))))


def _check_folder(folder: Path, *, recovering: bool) -> list[Path]:
    name = validate_name(folder.name)
    if folder.is_symlink() or not folder.is_dir() or folder.is_mount():
        raise ValueError('Unexpected entry in skill storage. Inspect before reset.')
    section = folder.parent.name
    archive = section == 'revisions'
    if not archive and not safe_path(folder, 'SKILL.md').is_file():
        # A committed combined reset may have unlinked the file just before
        # interruption. Recovery also checks the original directory identity.
        if recovering and not any(folder.iterdir()):
            return [folder]
        raise ValueError('Missing private skill. Inspect before reset.')
    pattern = r'[1-9][0-9]*\.md' if archive else r'SKILL\.md'
    files = []
    for path in folder.iterdir():
        if (not re.fullmatch(pattern, path.name) or path.is_symlink()
                or not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError('Unexpected skill file. Inspect before reset.')
        meta = parse(path, name)['metadata']
        if not valid_metadata(meta, section) or (archive and meta['revision'] != path.stem):
            raise ValueError('Unrecognized skill metadata. Inspect before reset.')
        files.append(path)
    return [*files, folder]


def reset_plan(root: Path, database: Path | str | None, *, recovering: bool = False) -> list[Path]:
    """Reject unfamiliar files before removing any entry, even during a combined reset."""
    root = safe_path(root)
    if database and Path(database).resolve().is_relative_to(root.resolve()):
        raise ValueError('Skill reset refused. The active database is inside skill storage.')
    if not root.exists():
        return []
    location = root.resolve()
    if (not root.is_dir() or root.is_mount()
            or any(point.is_relative_to(location) for point in paths.mount_points())):
        raise ValueError('Reset requires a private skills directory.')
    plan = []
    for section in root.iterdir():
        if (section.name not in ORIGINS or section.is_symlink()
                or not section.is_dir() or section.is_mount()):
            raise ValueError('Unexpected directory or file in skill storage. Inspect before reset.')
        for folder in section.iterdir():
            plan.extend(_check_folder(folder, recovering=recovering))
        plan.append(section)
    return [*plan, root]
