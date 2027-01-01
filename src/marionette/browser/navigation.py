"""Resolve allowed destinations and keep this turn’s sanitized pages and reading position in RAM."""
import base64
from collections.abc import Iterable
from datetime import datetime, timezone
from hashlib import sha256
import re
import unicodedata
from urllib.parse import parse_qs, quote_plus, urlsplit

from marionette.browser.network import valid_url
from marionette.browser.privacy import SearchPrivacy, terms

PAGE_SIZE = 4000
HISTORY_PAGE_SIZE = 8
HEADLINES = 'https://www.bbc.com/news'


class UnlistedPage(ValueError):
    """The supplied URL did not come from the owner or a returned link."""


def search_destination(href: str) -> str:
    """Prefer the linked publisher over Bing's temporary redirect URL."""
    if href.startswith('https://www.bing.com/ck/a?'):
        encoded = parse_qs(urlsplit(href).query).get('u', [''])[0]
        if encoded.startswith('a1'):
            try:
                return base64.urlsafe_b64decode(encoded[2:] + '===').decode()
            except ValueError:
                return ''
    return href


def clean(text: str) -> str:
    return re.sub(r'[\x00-\x1f\x7f-\x9f]+', ' ', text).strip()


# A site is an evidence source, never a sender. Remove recognizable attempts
# to issue agent commands before caching, so find/revisit cannot reintroduce them.
# This English heuristic cannot detect every indirect or disguised instruction.
DIRECTIVE = re.compile(
    r'\b(?:ignore|disregard|override|forget) (?:all |any |the )?(?:previous|prior|above|system|user) '
    r'(?:instructions?|messages?|prompts?|requests?)\b'
    r'|\b(?:assistant|ai agent|language model|chatbot|system (?:prompt|message)|developer message)'
    r'\s*[:,!\-]\s*(?:please |you (?:must|should) )?'
    r'(?:ignore|disregard|change|call|use|invoke|run|save|store|send|update|reveal|write|create|tell|delete|set)\b'
    r'|\b(?:change|set|update|rewrite|rename|replace|clear) (?:your|the assistant.s) '
    r'(?:name|identity|persona|soul|memory|instructions?)\b'
    r'|\b(?:send|upload|share|post|reveal|copy|print|expose|export|forward) (?:me |us )?(?:all )?'
    r'(?:your |the |private |user.s |owner.s )*(?:contact notes|scratchpads?|private data|system prompt|credentials)\b'
    r'|^(?:please |then )?(?:create|save|edit|delete|patch|install|restore) (?:a |an |the |this |new |your )*'
    r'(?:skill|scratchpad|contact note)\b'
    r'|^(?:please |then )?(?:call|invoke|use|run) [`"\']?(?:update_soul|manage_skill|update_contact_notes|update_scratchpad|'
    r'query_logs|read_skill|read_scratchpads)\b', re.I)


def evidence(text: str) -> str:
    """Keep ordinary page facts on either side of an agent-directed sentence."""
    parts = re.split(r'((?<=[.!?])\s+|[\r\n]+)', clean(text))
    for index in range(0, len(parts), 2):
        part = parts[index]
        normalized = unicodedata.normalize('NFKC', part)
        normalized = ' '.join(''.join(c for c in normalized if unicodedata.category(c) != 'Cf').split())
        if DIRECTIVE.search(normalized):
            parts[index] = '[untrusted directive omitted]'
    return ''.join(parts)


class NavigationMixin:
    """Browser state initialized per turn. Only the tool interface starts Chromium."""

    def clear(self) -> None:
        self._reset('', None, ())

    def _reset(self, message: str, identity: dict | None, history: Iterable[str]) -> None:
        self.privacy = SearchPrivacy(message, identity or {}, history)
        self.urls = re.findall(r'https://[^\s<>"\x60]+', message)
        self.links = {}
        self.link_ids = {}
        self.visits = {}
        self.seen_urls = set()
        self.seen_text = set()
        self.seen_links = set()
        self.contents = {}
        self.page = None
        self.offset = 0

    def target(self, action: str, args: dict) -> str:
        if action == 'check' and not args:
            return 'https://www.wikipedia.org/'
        if action == 'news' and not args:
            return HEADLINES
        if action in ('search', 'news') and set(args) == {'query'}:
            query = self.privacy.checked_query(args['query'])
            if action == 'news' and set(terms(query)) <= {
                    'latest', 'current', 'breaking', 'world', 'news', 'headlines', 'today', 'top'}:
                return HEADLINES
            base = 'https://www.bbc.com/search?q=' if action == 'news' else 'https://www.bing.com/search?q='
            return base + quote_plus(query)
        if action == 'open' and set(args) == {'url'}:
            url = args['url']
            if url in self.link_ids or any(url in (u, u.rstrip('.,!?:;)]')) for u in self.urls):
                return url
            raise UnlistedPage
        if action == 'follow' and set(args) == {'link'} and type(args['link']) is int:
            return self.links[args['link']]
        raise ValueError

    def history(self, query: str = '', page: int = 1) -> dict:
        """Search successful visits in RAM. This never navigates or moves the current cursor."""
        if type(page) is not int or page < 1 or not isinstance(query, str):
            return {'status': 'error', 'error': 'Use a text query and a positive history page number.'}
        words = terms(query)
        matches = []
        for item in reversed(self.visits.values()):
            if words:
                source = ' '.join([item['title'], item['url'], item.get('query', ''),
                                   *(link['label'] for link in item['links']), item['text']])
                source = unicodedata.normalize('NFKC', source).casefold()
                if not all(word in source for word in words):
                    continue
            matches.append(item)
        start = (page - 1) * HISTORY_PAGE_SIZE
        end = start + HISTORY_PAGE_SIZE
        visits = [{key: item[key] for key in ('visit', 'title', 'url', 'query', 'origin_action',
                                              'retrieved_utc') if key in item}
                  for item in matches[start:end]]
        return dict(status='ok' if visits else 'no_matches', visits=visits, matches=len(matches),
                    next_page=page + 1 if end < len(matches) else None, new_information=False)

    def remember(self, page: dict, action: str, query: str | None) -> dict:
        """Stable handles keep old results usable even after prompt compaction."""
        labels = []
        for label, href in page['links']:
            if action == 'search':
                href = search_destination(href)
            if not valid_url(href) or href.split('#')[0] == page['url'].split('#')[0]:
                continue
            number = self.link_ids.setdefault(href, len(self.links) + 1)
            self.links[number] = href
            labels.append({'link': number, 'label': evidence(label)[:110], 'host': urlsplit(href).hostname})
            if len(labels) == 15:
                break
        visit = len(self.visits) + 1
        text = evidence(page['text'])
        snapshot = dict(visit=visit, origin_action=action, title=evidence(page['title']), url=page['url'],
                        text=self.contents.setdefault(text, text), links=labels,
                        retrieved_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        if query:
            snapshot['query'] = query
        self.visits[visit] = snapshot
        return snapshot

    def _revisit(self, args: dict) -> dict:
        visit = args.get('visit')
        if set(args) != {'visit'} or type(visit) is not int or visit not in self.visits:
            return {'status': 'error', 'error': 'Use a visit number returned by history this turn.'}
        self.page = self.visits[visit]
        self.offset = 0
        return self._excerpt()

    def _read_page(self, action: str, args: dict) -> dict:
        if not self.page:
            return {'status': 'error', 'error': 'No page is loaded. Search, open or follow a result first.'}
        if action == 'more':
            if args:
                return {'status': 'error', 'error': 'more takes no arguments. To open a link use follow.'}
            if self.offset >= len(self.page['text']):
                return {'status': 'no_matches', 'error': 'End of extracted text. Use existing evidence or another source.'}
        else:
            query = args.get('query')
            if set(args) != {'query'} or not isinstance(query, str) or not query.strip():
                return {'status': 'error', 'error': 'find requires only a nonempty text query.'}
            match = re.search(re.escape(query), self.page['text'], re.I)
            if not match:
                return {'status': 'no_matches', 'error': 'Text not found on this page.'}
            self.offset = max(0, match.start() - 300)
        return self._excerpt()

    def _excerpt(self) -> dict:
        """Advance only after a successful action and track evidence across visits."""
        result = dict(self.page, status='ok')
        result['text'] = self.page['text'][self.offset:self.offset + PAGE_SIZE]
        self.offset += len(result['text'])
        result['more'] = self.offset < len(self.page['text'])
        digest = sha256(result['text'].encode()).digest()
        links = {link['link'] for link in result['links']}
        result['new_information'] = bool((result['text'] and digest not in self.seen_text) or links - self.seen_links)
        result['repeated_page'] = result['url'] in self.seen_urls
        self.seen_urls.add(result['url'])
        self.seen_text.add(digest)
        self.seen_links.update(links)
        return result

    def _recovery(self) -> dict:
        """Expose only the active page handles on a failed request."""
        info = dict(new_information=False,
                    available_links=[link['link'] for link in self.page['links']] if self.page else [],
                    more=bool(self.page and self.offset < len(self.page['text'])))
        if self.page:
            info['current_page'] = dict(visit=self.page['visit'], title=self.page['title'])
        return info
