"""Rank visible skills and select short, trusted sections for the current turn."""
from collections import Counter, defaultdict
from collections.abc import Iterable
import re

from marionette.skills.validation import CONTENT_LIMIT, validate_text

MAX_SUGGESTIONS = 3


# Keep expansion small and inspectable. Exact names and phrases always win.
FILLERS = set('a an the in of on my about how to do i can why did is for and please'.split())
ALIASES = {
    'checking': 'check', 'verify': 'check', 'verification': 'check',
    'editing': 'edit', 'options': 'alternatives', 'emotional': 'emotions',
    'support': 'empathy', 'fix': 'corrections', 'fail': 'errors',
    'critically': 'critical', 'evaluate': 'check', 'conflicting': 'conflict',
    'claims': 'facts', 'evidence': 'sources',
}


def tokenize(text: str) -> list[str]:
    return re.findall(r'[^\W_]+', text.casefold())


def term(word: str) -> str:
    word = ALIASES.get(word, word)
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 3 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        return word[:-1]
    return word


def search_score(skill: dict, query: str, words: list[str]) -> tuple[int, int]:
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


def overlap_words(content: str) -> set[str]:
    return {term(w) for w in tokenize(content) if w not in FILLERS}


def similar_words(left: set[str], right: set[str]) -> bool:
    # A high fraction of shared words is a review hint, never a reason to block.
    shared = len(left & right)
    return shared >= 3 and shared * 2 >= len(left | right)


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


def intent_index(skills: Iterable[dict], *, public: bool = False) -> dict:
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


def relevance(index: dict, message: str) -> Counter:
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


def ranked_names(scores: Counter) -> list[str]:
    return sorted(scores, key=lambda name: (-scores[name], name))[:MAX_SUGGESTIONS]


def turn_guidance(foundations: dict, intents: dict, message: str, previous_message: str) -> list[dict]:
    """Combine trusted advice. Only the caller's same-conversation text supplies continuity."""
    from marionette.chat.turn_clock import WORLD_QUERY
    text = ' '.join(message.casefold().split())
    scores = relevance(intents, text)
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
        prior = relevance(intents, previous_message)
        for rank, name in enumerate(ranked_names(prior)):
            scores[name] += MAX_SUGGESTIONS - rank
    result = []
    for name in ranked_names(scores):
        if name not in foundations:
            continue
        for section in (sections.get(name, 'Procedure'), 'Verification', 'When to use'):
            content = foundations[name]['content']
            body = content.partition('## ' + section + '\n')[2].split('\n## ', 1)[0].strip()
            if body and len(body) <= 1500:
                result.append(dict(name=name, section=section, guidance=body))
                break
    return result


def advisories(skipped: list[str], overlaps: list[str]) -> dict:
    info = {}
    if skipped:
        info['warning'] = (f'Skipped {len(skipped)} unavailable private skills. '
                           f'Operator review required: {", ".join(skipped[:5])}.')
    if overlaps:
        info['possible_overlaps'] = overlaps[:MAX_SUGGESTIONS]
    return info


def check_creation(skills: Iterable[dict], content: str) -> list[str]:
    """Block identical procedures. Return less certain matches for review."""
    overlaps = []
    proposed = overlap_words(content)
    for existing in skills:
        if existing['content'].split() == content.split():
            raise ValueError(f"Duplicate blocked. Identical procedure already exists as {existing['name']}. "
                             "No write. Stop and report the existing name.")
        if similar_words(proposed, overlap_words(existing['content'])):
            overlaps.append(existing['name'])
    return overlaps


def listing(skills: Iterable[dict], skipped: list[str], *, foundational_count: int, page_size: int,
            query: str, page: int, compare_content: str | None) -> dict:
    """Score only the supplied catalog. Iterating it may report damaged private entries."""
    if type(page) is not int or not 1 <= page <= 10**9 or not isinstance(query, str) or len(query) > 200:
        raise ValueError('Use a positive page number and a short search phrase.')
    if compare_content is not None:
        compare_content = validate_text(compare_content, CONTENT_LIMIT, True)
        proposed = overlap_words(compare_content)
    overlaps, matches = [], []
    offset = (page - 1) * page_size
    query = query.casefold().strip()
    tokens = tokenize(query)
    words = [word for word in tokens if word not in FILLERS] or tokens
    best = 0
    for skill in skills:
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
    end = offset + page_size
    info = advisories(skipped, overlaps)
    if matches and best < len(words):
        info['partial_match'] = True
    return dict(foundational_count=foundational_count, total_matches=len(matches),
                skills=[item for _, _, item in matches[offset:end]],
                next_page=page + 1 if len(matches) > end else None, **info)
