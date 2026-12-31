"""Local procedural memory. One atomic Markdown snapshot per revision, serialized by the turn lock."""
from collections import Counter, defaultdict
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


# Keep expansion small and inspectable. Exact names and phrases always win.
FILLERS = set('a an the in of on my about how to do i can why did is for and please'.split())
ALIASES = {
    'checking': 'check', 'verify': 'check', 'verification': 'check',
    'editing': 'edit', 'options': 'alternatives', 'emotional': 'emotions',
    'support': 'empathy', 'fix': 'corrections', 'fail': 'errors',
    'critically': 'critical', 'evaluate': 'check', 'conflicting': 'conflict',
    'claims': 'facts', 'evidence': 'sources',
}


def tokenize(text):
    return re.findall(r'[^\W_]+', text.casefold())


def term(word):
    word = ALIASES.get(word, word)
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        return word[:-1]
    return word


def search_score(skill, query, words):
    """Score coverage first, then prefer direct matches to expanded words."""
    name = skill['name']
    if query == name:
        return len(words), 4 * len(words) + 2
    keywords = [' '.join(tokenize(key)) for key in skill['keywords']]
    if words and ' '.join(tokenize(query)) in keywords:
        return len(words), 4 * len(words) + 1
    description = skill['description'].casefold()
    expanded = {term(w) for w in tokenize(' '.join([name, description, *keywords]))}
    score = hits = 0
    for word in words:
        if word in keywords:
            score += 4
        elif word in name:
            score += 3
        elif word in description:
            score += 2
        elif term(word) in expanded or any(word in key for key in keywords):
            score += 1
        else:
            continue
        hits += 1
    return hits, score


def overlap_words(content):
    return {term(w) for w in tokenize(content) if w not in FILLERS}


def similar_words(left, right):
    # A high fraction of shared words is a review hint, never a reason to block.
    shared = len(left & right)
    return shared >= 3 and shared * 2 >= len(left | right)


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
        try:
            fields[key] = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid skill header.') from exc
    if fields.get('name') != name:
        raise ValueError('Skill name does not match its folder.')
    # The blank line and final newline added by render are outside the body budget.
    content = content.removeprefix('\n').removesuffix('\n')
    return dict(name=name, description=validate_text(fields.get('description'), 200),
                keywords=validate_keywords(fields.get('keywords', [])),
                content=validate_text(content, 6000, True), metadata=fields.get('metadata'))


# Additional intent vocabulary complements the public catalog. These are ranking
# hints, never eligibility checks for a tool or instruction to perform an action.
SOCIAL = ('hi', 'hello', 'hey', 'hi there', 'hello there', 'hey there', 'good morning',
          'good afternoon', 'good evening', 'good night', 'thanks', 'thank you', 'how are you',
          'nice to meet you')

INTENTS = {
    'communication-and-connections': SOCIAL,
    'self-understanding': ('capabilities', 'who you are', 'yourself', 'your own', 'what can you do', 'runtime'),
    'soul-management': ('your name', 'call yourself', 'who you want', 'your role', 'personal assistant'),
    'self-reflection-and-learning': ('improve yourself', 'learn from', 'do differently', 'reflect'),
    'tool-usage': ('tools', 'can you access', 'can you schedule', 'available to you', 'tool failure', 'shell', 'toolset'),
    'log-querying': ('setup', 'local configuration', 'running on', 'system status', 'runtime', 'your own capabilities'),
    'diagnostic-interpretation': ('diagnose', 'investigate', 'slow replies', 'review the logs'),
    'chromium-browser': ('browse', 'look online', 'find references', 'online research'),
    'reasoning-and-verification': ('how many', 'verify', 'is that correct', 'contradictory', 'evidence'),
    'memory-management': ('reset', 'tonight', 'going out', 'temporary', 'do not save', 'this evening',
                          'hypothetically', 'if someone', 'my friend', 'for this answer', 'preferring'),
    'contact-management': ('i prefer', 'my favorite', 'my favourite', 'contact notes', 'remember my'),
    'privacy-and-permissions': ('another contact', 'different contact', 'private', 'another user'),
    'skill-management': ('create a skill', 'procedure', 'keyword phrase', 'teach yourself'),
    'scratchpad-management': ('working notes', 'scratchpad', 'unfinished work'),
    'context-management': ('resume', 'left off', 'pick up where'),
}
WEAK_TERMS = FILLERS | set('you we your their this with what from one when where who current use read '
                           'useful by if which or it at new up out are work save message skill'.split())


def intent_index(skills, *, public=False):
    """Index weighted words and exact token sequences once per catalog snapshot."""
    postings = defaultdict(dict)
    for skill in skills:
        name = skill['name']

        def add(words, weight):
            if words:
                postings[words][name] = max(weight, postings[words].get(name, 0))

        add(tuple(tokenize(name)), 30)
        for word in tokenize(name + ' ' + skill['description']):
            if word not in WEAK_TERMS:
                add((term(word),), 1)
        for key in skill['keywords']:
            tokens = tokenize(key)
            # A singular unit (metric) or a count of people rarely means diagnostics or contacts.
            if public and key in ('metrics', 'people'):
                continue
            add(tuple(map(term, tokens)), 6 if len(tokens) > 1 else 4)
        if public:
            for phrase in INTENTS.get(name, ()):
                add(tuple(map(term, tokenize(phrase))), 7)
    return postings


def relevance(index, message):
    """Repeated occurrences of a term do not inflate relevance."""
    scores = Counter()
    if not index:
        return scores
    words = tokenize(message)
    normalized = list(map(term, words))
    seen = set()
    for n in {len(k) for k in index}:
        for i in range(len(words) - n + 1):
            for key in (tuple(words[i:i+n]), tuple(normalized[i:i+n])):
                if key in index and key not in seen:
                    seen.add(key)
                    scores.update(index[key])
    return Counter({name: score for name, score in scores.items() if score >= 3})


def ranked_names(scores):
    return sorted(scores, key=lambda name: (-scores[name], name))[:3]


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
        self._intents = intent_index(self.base.values(), public=True)
        self.index = '\n'.join(f"{name} — {self.base[name]['description']}"
                               for name in sorted(self.base)[:PAGE_SIZE])

    def read(self, name, *, owner=False):
        validate_name(name)
        base = self.base.get(name)
        if owner:
            # A future checkout may introduce a foundation with a previously personal name.
            learned = safe_path(self.root, 'learned', name, 'SKILL.md')
            path = learned if not base or learned.parent.exists() else safe_path(self.root, 'overrides', name, 'SKILL.md')
            if path.parent.exists():
                skill = parse(path, name)
                meta = skill['metadata']
                if (not isinstance(meta, dict) or meta.get('schema') != '1'
                        or not all(isinstance(v, str) for v in meta.values())
                        or meta.get('origin') != ('learned' if path == learned else 'override')
                        or not all(meta.get(k) for k in ('uuid', 'created_at', 'revision'))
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

    def turn_guidance(self, message, *, previous_message=''):
        """Combine trusted advice. Only the caller's same-conversation text supplies continuity."""
        from turn_clock import WORLD_QUERY
        text = ' '.join(message.casefold().split())
        scores = relevance(self._intents, text)
        sections = {'chromium-browser': 'Verification'}
        if WORLD_QUERY.search(text) or re.search(
                r"\b(?:what(?:'s| is)? (?:the )?(?:current |local )?(?:time|date)|time (?:is it|in)|utc|gmt|clock)\b", text):
            scores['log-querying'] += 12
            sections['log-querying'] = 'When to skip'
        if ' '.join(tokenize(text)) in SOCIAL:
            sections['communication-and-connections'] = 'When to skip'
        # Comparing supplied excerpts often calls for matching evidence already in the message.
        if re.search(r'\b(?:supplied|provided|following) (?:sources|excerpts|passages)\b|'
                     r'\b(?:source )?a: .+\b(?:source )?b: ', text):
            sections['chromium-browser'] = 'When to skip'
        if 'how many' in text:
            sections['reasoning-and-verification'] = 'Common mistakes'
        if 'keyword' in text:
            sections['skill-management'] = 'Verification'
        if previous_message and re.search(
                r"^(?:continue|go on|what (?:about|else|do you want)|how (?:about|would you)|"
                r"why|tell me more|and|then|try again)\b|\b(?:those|that|them|the same)\b", text):
            prior = relevance(self._intents, previous_message)
            for rank, name in enumerate(ranked_names(prior)):
                scores[name] += 3 - rank
        result = []
        for name in ranked_names(scores):
            if name not in self.base:
                continue
            for section in (sections.get(name, 'Procedure'), 'Verification', 'When to use'):
                content = self.base[name]['content']
                body = content.partition('## ' + section + '\n')[2].split('\n## ', 1)[0].strip()
                if body and len(body) <= 1500:
                    result.append(dict(name=name, section=section, guidance=body))
                    break
        return result

    def private_matches(self, message, *, owner=False):
        """Re-read private metadata after revisions or resets. Expose only relevant names."""
        if not owner or not message:
            return []
        try:
            private = (skill for skill in self._visible_skills(True, [])
                       if skill['metadata']['origin'] != 'foundational' and not skill.get('name_conflict'))
            return ranked_names(relevance(intent_index(private), message))
        except (OSError, ValueError):
            return []  # An inaccessible private directory cannot prevent ordinary conversation.

    def fingerprint(self, name):
        return hashlib.sha256(render(self.base[name]).encode()).hexdigest()

    def _visible_skills(self, owner, skipped):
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

    @staticmethod
    def _advisories(skipped, overlaps):
        info = {}
        if skipped:
            info['warning'] = (f'Skipped {len(skipped)} unavailable private skills. '
                               f'Operator review required: {", ".join(skipped[:5])}.')
        if overlaps:
            info['possible_overlaps'] = overlaps[:3]
        return info

    def listing(self, *, owner=False, query='', page=1, compare_content=None):
        if type(page) is not int or not 1 <= page <= 10**9 or not isinstance(query, str) or len(query) > 200:
            raise ValueError('Use a positive page number and a short search phrase.')
        if compare_content is not None:
            compare_content = validate_text(compare_content, 6000, True)
            proposed = overlap_words(compare_content)
        skipped, overlaps, matches = [], [], []
        offset = (page - 1) * PAGE_SIZE
        query = query.casefold().strip()
        tokens = tokenize(query)
        words = [word for word in tokens if word not in FILLERS] or tokens
        best = 0
        for skill in self._visible_skills(owner, skipped):
            name = skill['name']
            if compare_content is not None and (
                    compare_content.split() == skill['content'].split()
                    or similar_words(proposed, overlap_words(skill['content']))):
                overlaps.append(name)
            hits, score = search_score(skill, query, words)
            if query and hits * 2 <= len(words):
                continue
            if hits > best:
                best = hits
                matches.clear()
            if hits == best:
                item = dict(name=name, description=skill['description'])
                if skill['metadata']['origin'] != 'foundational':
                    item['private'] = True
                if skill.get('name_conflict'):
                    item['name_conflict'] = True
                matches.append((-score, name, item))
        matches.sort()
        end = offset + PAGE_SIZE
        info = self._advisories(skipped, overlaps)
        if matches and best < len(words):
            info['partial_match'] = True
        return dict(foundational_count=len(self.base), total_matches=len(matches),
                    skills=[item for _, _, item in matches[offset:end]],
                    next_page=page + 1 if len(matches) > end else None, **info)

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
        skipped, overlaps = [], []
        if action == 'create':
            proposed = overlap_words(skill['content'])
            for existing in self._visible_skills(True, skipped):
                if existing['content'].split() == skill['content'].split():
                    raise ValueError(f"Duplicate blocked. Identical procedure already exists as {existing['name']}. "
                                     "No write. Stop and report the existing name.")
                if similar_words(proposed, overlap_words(existing['content'])):
                    overlaps.append(existing['name'])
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
        return dict(name=name, revision=revision, changed=True, **self._advisories(skipped, overlaps))

    def archived(self, name, revision):
        """Read one verified snapshot from the active owner's revision chain."""
        current = self.read(name, owner=True)
        if current.get('name_conflict'):
            raise ValueError('Conflicting skill names. Operator reconciliation required.')
        if type(revision) is not int or not 1 <= revision < int(current['metadata']['revision']):
            raise ValueError('Choose a previous revision.')
        snapshot = parse(safe_path(self.root, 'revisions', name, f'{revision}.md'), name)
        meta = snapshot['metadata']
        if (not isinstance(meta, dict) or meta.get('uuid') != current['metadata']['uuid']
                or meta.get('revision') != str(revision) or meta.get('schema') != '1'):
            raise ValueError('Revision belongs to a different skill or snapshot.')
        return snapshot

    def restore(self, name, revision, *, expected=None, source=None):
        """Reapply an archived snapshot without rewriting the revision chain."""
        if expected is None:
            expected = int(self.read(name, owner=True)['metadata']['revision'])
        snapshot = self.archived(name, revision)
        return self.save('edit', name, revision=expected, source=source or f'operator restore {revision}',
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
                archive = section.name == 'revisions'
                if not archive and not safe_path(folder, 'SKILL.md').is_file():
                    raise ValueError('Missing private skill. Inspect before reset.')
                for path in folder.iterdir():
                    pattern = r'[1-9][0-9]*\.md' if archive else r'SKILL\.md'
                    if not re.fullmatch(pattern, path.name) or path.is_symlink() or not path.is_file():
                        raise ValueError('Unexpected skill file. Inspect before reset.')
                    meta = parse(path, name)['metadata']
                    origins = {'learned': {'learned'}, 'overrides': {'override'},
                               'revisions': {'foundational', 'learned', 'override'}}
                    if (not isinstance(meta, dict) or meta.get('schema') != '1'
                            or not all(isinstance(value, str) for value in meta.values())
                            or not meta.get('uuid') or meta.get('origin') not in origins[section.name]
                            or not meta.get('revision', '').isdecimal() or int(meta['revision']) < 1
                            or (meta['origin'] != 'foundational' and not meta.get('created_at'))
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
