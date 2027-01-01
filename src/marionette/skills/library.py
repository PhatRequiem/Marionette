"""Resolve the sender's skill catalog and coordinate private storage operations."""
from collections.abc import Iterator
from pathlib import Path
import uuid

from marionette.paths import FOUNDATIONS
from marionette.skills import discovery, revisions
from marionette.skills.validation import parse, render, reset_plan, safe_path, valid_metadata, validate_name

# Keep the startup check and existing snapshot readers on this import path.
__all__ = ['FOUNDATIONS', 'PAGE_SIZE', 'SkillLibrary', 'parse', 'render', 'safe_path', 'validate_name']
PAGE_SIZE = 25


class SkillLibrary:
    def __init__(self, data: Path | str, foundations: Path = FOUNDATIONS):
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
        self._intents = discovery.intent_index(self.base.values(), public=True)
        self.index = '\n'.join(f"{name} — {self.base[name]['description']}"
                               for name in sorted(self.base)[:PAGE_SIZE])

    def read(self, name: str, *, owner: bool = False) -> dict:
        validate_name(name)
        base = self.base.get(name)
        if owner:
            # A future checkout may introduce a foundation with a previously personal name.
            section = 'learned'
            path = safe_path(self.root, section, name, 'SKILL.md')
            if base and not path.parent.exists():
                section = 'overrides'
                path = safe_path(self.root, section, name, 'SKILL.md')
            if path.parent.exists():
                skill = parse(path, name)
                meta = skill['metadata']
                if not valid_metadata(meta, section):
                    raise ValueError('Invalid personal skill metadata.')
                if base and section == 'learned':
                    skill['name_conflict'] = True
                elif base and meta.get('base') != self.fingerprint(name):
                    skill['base_changed'] = True
                return skill
        if not base:
            raise LookupError('Skill not found.')
        return base

    def turn_guidance(self, message: str, *, previous_message: str = '') -> list[dict]:
        return discovery.turn_guidance(self.base, self._intents, message, previous_message)

    def private_matches(self, message: str, *, owner: bool = False) -> list[str]:
        """Re-read private metadata after revisions or resets. Expose only relevant names."""
        if not owner or not message:
            return []
        try:
            private = (skill for skill in self._visible_skills(True, [])
                       if skill['metadata']['origin'] != 'foundational' and not skill.get('name_conflict'))
            scores = discovery.relevance(discovery.intent_index(private), message)
            return discovery.ranked_names(scores)
        except (OSError, ValueError):
            return []  # An inaccessible private directory cannot prevent ordinary conversation.

    def fingerprint(self, name: str) -> str:
        return revisions.fingerprint(self.base[name])

    def _visible_skills(self, owner: bool, skipped: list[str]) -> Iterator[dict]:
        names = set(self.base)
        if owner:
            directory = safe_path(self.root, 'learned')
            if directory.exists():
                for folder in directory.iterdir():
                    try:
                        names.add(validate_name(folder.name))
                    except ValueError:
                        skipped.append('<invalid name>')
        for name in sorted(names):
            try:
                yield self.read(name, owner=owner)
            except (LookupError, OSError, ValueError):
                # Discovery only. Direct reads, edits and deletion remain strict.
                if not owner:
                    raise
                skipped.append(name)

    def listing(self, *, owner: bool = False, query: str = '', page: int = 1,
                compare_content: str | None = None) -> dict:
        skipped = []
        return discovery.listing(self._visible_skills(owner, skipped), skipped,
                                 foundational_count=len(self.base), page_size=PAGE_SIZE,
                                 query=query, page=page, compare_content=compare_content)

    def save(self, action: str, name: str, *, source: str, **args) -> dict:
        validate_name(name)
        try:
            previous = self.read(name, owner=True)
        except LookupError:
            previous = None
        skill = revisions.prepare(action, name, previous, self.base.get(name), source, args)
        skipped, overlaps = [], []
        if action == 'create':
            overlaps = discovery.check_creation(self._visible_skills(True, skipped), skill['content'])
        result = revisions.publish(self.root, skill, previous)
        return {**result, **discovery.advisories(skipped, overlaps)}

    def archived(self, name: str, revision: int) -> dict:
        return revisions.archived(self.root, self.read(name, owner=True), revision)

    def restore(self, name: str, revision: int, *, expected: int | None = None,
                source: str | None = None) -> dict:
        """Reapply an archived snapshot without rewriting the revision chain."""
        if expected is None:
            expected = int(self.read(name, owner=True)['metadata']['revision'])
        snapshot = self.archived(name, revision)
        return self.save('edit', name, revision=expected, source=source or f'operator restore {revision}',
                         description=snapshot['description'], content=snapshot['content'], keywords=snapshot['keywords'])

    def check_reset(self, *, database: Path | str | None = None) -> list[Path]:
        return reset_plan(self.root, database)

    def reset(self, *, database: Path | str | None = None) -> None:
        # Never sweep unrelated files that appear after preflight.
        for path in self.check_reset(database=database):
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
