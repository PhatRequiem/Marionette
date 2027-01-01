"""Reject sensitive search and news terms locally before encoding a query."""
from collections.abc import Iterable
import json
import re
import unicodedata

from marionette.browser.network import public_name

QUERY_LIMIT = 160


def terms(text: str) -> list[str]:
    return re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold())


class PrivateQuery(ValueError):
    """Do not echo a rejected query into tool output."""


# Validate sensitive patterns before URL encoding, including inside search operators.
SENSITIVE = re.compile(
    r'[@\\%=]|(?:\d[\s.()+_/-]*){7}|\b(?:\d{1,3}\.){3}\d{1,3}\b'
    r'|\b(?:(?:sk|ghp|github|xox[baprs]|hf)[-_ ]|akia)[a-z0-9_-]{8,}'
    r'|\b[0-9a-f]{8}-[0-9a-f]{4}-'
    r'|\b(?=[a-z0-9]{12,}\b)(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])[a-z0-9]+'
    r'|\b\d{1,6}\s+(?:\w+\s+){1,4}(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|blvd)\b'
    r'|\b\w+\s+at\s+\w+\s+dot\s+\w+\b', re.I)
CREDENTIAL = re.compile(
    r'\b(?:password|passphrase|passcode|secret|api[ _-]?key|access[ _-]?token|token|bearer|pin|ssn)'
    r'\b(?:\s+is\b|\s*[:=]|\s+)\s*["\x27]?([\w.-]+)', re.I)


def public_syntax(text: str) -> bool:
    """Allow search operators and publisher/repository names, not arbitrary paths."""
    for part in text.split():
        if ':' in part and not re.fullmatch(r'[\w\-"]+:', part):
            operator, _, value = part.partition(':')
            if operator.lower() == 'site':
                if not public_name(value.lower()):
                    return False
            elif operator.lower() not in ('filetype', 'intitle', 'inurl') or not re.fullmatch(
                    r'[\w.-]+', value):
                return False
        if '/' in part and not re.fullmatch(r'\w[\w.-]*/\w[\w.-]*', part.strip('"')):
            return False
    return True


class SearchPrivacy:
    """Turn-local comparisons against already supplied context. No additional file access."""

    def __init__(self, message: str, identity: dict, history: Iterable[str]):
        self.blocked = set()
        for key in ('display_name', 'preferred_name', 'sender_id', 'contact_uuid'):
            self.blocked.update(terms(identity.get(key) or ''))
        self.private_names = {tuple(terms(name)) for name in identity.get('private_skill_matches', ())}
        private = [identity.get('contact_notes', {}).get('content', '')]
        for key in ('scratchpads', 'personal_scratchpads'):
            private.extend(pad['content'] for pad in identity.get(key, {}).values())
        self.phrases = set()
        for text in private:
            self.protect_text(text)
        self.protect_credentials(message)
        for text in history:
            self.protect_credentials(text)

    def protect_credentials(self, text: str) -> None:
        text = unicodedata.normalize('NFKC', text)
        for value in CREDENTIAL.findall(text):
            self.blocked.update(terms(value))
        for handle in re.findall(r'[\w.+-]{0,128}@', text):
            self.blocked.update(terms(handle[:-1]))

    def protect_text(self, text: object) -> None:
        if isinstance(text, str):
            self.protect_credentials(text)
            words = terms(text)
            self.phrases.update(zip(words, words[1:], words[2:]))
            # Also recognize short private markers that would not form a trigram.
            self.blocked.update(w for w in words if len(w) >= 6 and
                                any(c.isalpha() for c in w) and any(c.isdigit() for c in w))

    def observe_local(self, tool: str, args: dict, result: dict) -> None:
        """Extend comparison sets from data seen in this turn, without rereading files."""
        if tool in ('update_contact_notes', 'update_soul', 'update_scratchpad',
                    'read_scratchpads', 'manage_skill', 'read_skill', 'list_skills'):
            for key in ('content', 'new_text', 'old_text', 'description', 'compare_content'):
                self.protect_text(args.get(key))
            for pad in result.get('pads', {}).values():
                self.protect_text(pad.get('content'))
            if tool != 'read_skill' or result.get('private'):
                self.protect_text(result.get('content'))
            for item in [result, *result.get('skills', [])]:
                if item.get('private') or tool == 'manage_skill':
                    if item.get('name'):
                        self.private_names.add(tuple(terms(item['name'])))
                    self.protect_text(item.get('description'))
                    for keyword in item.get('keywords', []):
                        self.protect_text(keyword)
            if tool == 'manage_skill' and result.get('success'):
                for keyword in args.get('keywords', []):
                    self.protect_text(keyword)
            for name in result.get('possible_overlaps', []):
                self.private_names.add(tuple(terms(name)))
        elif tool == 'query_logs':
            # Public product names from setup are useful research terms.
            self.protect_credentials(json.dumps(result, ensure_ascii=False))
            for key in ('message_id', 'conversation_id', 'session_id'):
                if result.get(key):
                    self.blocked.update(terms(str(result[key])))

    def checked_query(self, query: str) -> str:
        if not isinstance(query, str) or len(query) > QUERY_LIMIT:
            raise ValueError
        text = unicodedata.normalize('NFKC', query)
        words = terms(text)
        if not words or len(text) > QUERY_LIMIT or any(len(word) > 24 for word in words):
            raise ValueError
        if (not text.isprintable() or not public_syntax(text)
                or SENSITIVE.search(text) or CREDENTIAL.search(text)
                or self.blocked.intersection(words)
                or any(tuple(words[i:i+len(name)]) == name for name in self.private_names for i in range(len(words)))
                or self.phrases.intersection(zip(words, words[1:], words[2:]))):
            raise PrivateQuery
        return ' '.join(text.split())
