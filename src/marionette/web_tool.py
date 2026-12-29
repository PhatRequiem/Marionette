"""Owner-only public HTTPS lookups. No browser state, proxy, or model-supplied headers."""
from datetime import datetime, timezone
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import re
import socket
import ssl
from threading import Timer
import time
from urllib.parse import quote, urlencode, urljoin, urlsplit
import xml.etree.ElementTree as ET

from qwen_agent.tools import BaseTool

FEEDS = ('https://feeds.bbci.co.uk/news/world/rss.xml',
         'https://www.pbs.org/newshour/feeds/rss/headlines',
         'https://www.theguardian.com/world/rss')
CHECK_URL = 'https://en.wikipedia.org/robots.txt'
MAX_BYTES = 1_500_000
MAX_CALLS = 3
AGENT = 'Marionette/1.0 (https://github.com/PhatRequiem/Marionette)'


def address(url):
    """Only fully qualified ASCII DNS names on the standard HTTPS port."""
    if len(url) > 1500 or re.search(r'[\s\x00-\x1f\x7f\\]', url):
        raise ValueError
    parts = urlsplit(url)
    host = parts.hostname or ''
    if (parts.scheme != 'https' or parts.netloc.lower() not in (host, host + ':443')
            or len(host) > 253 or not re.fullmatch(
                r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', host)
            or host.endswith(('.localhost', '.local', '.internal', '.home.arpa', '.onion'))):
        raise ValueError
    return parts


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return min(left, 4)


class PublicHTTPS(http.client.HTTPSConnection):
    """Resolve once. Connect to the validated numeric address, verify TLS for the name."""
    def connect(self):
        remaining(self.deadline)
        answers = socket.getaddrinfo(self.host + '.', 443, type=socket.SOCK_STREAM)
        for _, _, _, _, endpoint in answers:
            ip = ipaddress.ip_address(endpoint[0])
            if (not ip.is_global or ip.is_multicast or ip.is_reserved
                    or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
                raise ValueError
        # Prefer IPv4 on hosts without a working IPv6 route.
        for family, kind, proto, _, endpoint in sorted(answers, key=lambda a: a[0] != socket.AF_INET):
            timeout = remaining(self.deadline)
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                sock.connect(endpoint)
            except OSError:
                sock.close()
                continue
            with sock:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            return
        raise OSError('No reachable address')


def interrupt(sock):
    # An inactivity timeout alone cannot stop a slow trickle of response headers.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def fetch(url, deadline):
    for _ in range(4):
        parts = address(url)
        conn = PublicHTTPS(parts.hostname, timeout=remaining(deadline), context=ssl.create_default_context())
        conn.deadline = deadline
        timer = None
        try:
            target = quote(parts.path or '/', safe="/%:@!$&'()*+,;=-._~")
            if parts.query:
                target += '?' + quote(parts.query, safe="/%:@!$&'()*+,;=?-._~")
            conn.request('GET', target, headers={'User-Agent': AGENT, 'Accept-Encoding': 'identity'})
            timer = Timer(max(0, deadline - time.monotonic()), interrupt, args=(conn.sock,))
            timer.daemon = True
            timer.start()
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader('Location'):
                    url = urljoin(url, response.getheader('Location'))
                    continue
                if response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity':
                    raise OSError('Page unavailable')
                mime = response.headers.get_content_type()
                if mime not in ('text/html', 'text/plain', 'application/xhtml+xml', 'application/json',
                                'application/xml', 'text/xml', 'application/rss+xml'):
                    raise ValueError
                data = bytearray()
                while len(data) <= MAX_BYTES:
                    remaining(deadline)
                    chunk = response.read1(32768)
                    if not chunk:
                        return url, mime, data.decode('utf-8', errors='replace')
                    data.extend(chunk)
                raise ValueError
        finally:
            if timer:
                timer.cancel()
            conn.close()
    raise ValueError


class Page(HTMLParser):
    hidden = {'style', 'script', 'svg', 'noscript', 'template', 'nav', 'footer', 'iframe'}

    def __init__(self):
        super().__init__()
        self.skip = []
        self.text = []
        self.title = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.skip.append(tag)
        if tag == 'title':
            self.in_title = True

    def handle_endtag(self, tag):
        if self.skip and tag == self.skip[-1]:
            self.skip.pop()
        if tag == 'title':
            self.in_title = False

    def handle_data(self, text):
        if not self.skip:
            (self.title if self.in_title else self.text).append(text)


def plain(text):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]+', ' ', text).split())


def extract(html):
    page = Page()
    page.feed(html)
    page.close()
    return plain(' '.join(page.title))[:180], plain(' '.join(page.text))


def feed_items(text):
    if '<!DOCTYPE' in text or '<!ENTITY' in text:
        raise ValueError
    for entry in ET.fromstring(text).findall('./channel/item'):
        yield (entry.findtext('link'), entry.findtext('title'), entry.findtext('description'),
               entry.findtext('pubDate'))


def search_items(source, text):
    data = json.loads(text)
    if source == 'wiki':
        for row in data['pages']:
            yield ('https://en.wikipedia.org/wiki/' + quote(row['key']), row['title'], row['excerpt'], None)
    else:
        for row in data:
            yield (row['URL'], row['Title'], row.get('Snippet', ''), None)


def words(text):
    return re.findall(r'[^\W_]+', text.casefold())


def keywords(query, allowed):
    # Only terms present in the latest raw user message may leave via search.
    terms = words(query)
    if (not 1 <= len(terms) <= 8 or any(w not in allowed or len(w) > 24 or re.search(r'\d{7}', w)
                                       for w in terms)):
        raise ValueError
    return ' '.join(terms)


def lookup(action, query, deadline):
    if action == 'news':
        sources = [('feed', url) for url in FEEDS]
    else:
        params = urlencode({'q': query})
        sources = [('wiki', 'https://en.wikipedia.org/w/rest.php/v1/search/page?' + params + '&limit=4'),
                   ('wiby', 'https://www.wiby.me/json/?' + params)]
    results = {}
    reached = 0
    terms = set(words(query)) - {'news', 'latest', 'today', 'headlines', 'current', 'world',
                                 'on', 'the', 'and', 'in', 'about', 'of', 'a', 'from', 'recent', 'top'}
    for source, url in sources:
        try:
            _, _, text = fetch(url, deadline)
            items = list(feed_items(text) if source == 'feed' else search_items(source, text))
            reached += 1
            for position, (link, title, snippet, date) in enumerate(items[:100]):
                if not isinstance(link, str) or not isinstance(title, str):
                    continue
                try:
                    address(link)
                except ValueError:
                    continue
                title = plain(title)[:180]
                snippet = extract(snippet or '')[1][:350]
                score = len(terms.intersection(words(title + ' ' + snippet)))
                if source == 'feed' and terms and not score:
                    continue
                results[link] = (score, position, {
                    'url': link, 'title': title, 'excerpt': snippet, 'published': (date or '')[:64]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, ET.ParseError, http.client.HTTPException):
            continue
    if not reached:
        raise OSError
    ranked = sorted(results.values(), key=lambda item: (-item[0], item[1]))
    status = 'partial' if reached < len(sources) else 'ok'
    return {'status': status if ranked else 'no_matches',
            'sources_reached': reached, 'sources_total': len(sources),
            'results': [item for _, _, item in ranked[:5]]}


class Web(BaseTool):
    name = 'web'
    description = (
        'Read public internet sources. Use check to test external HTTPS, news for current events '
        '(recent BBC World, PBS and Guardian headlines filtered locally), search for Wikipedia and Wiby '
        '(small independent web index), read for one public HTTPS URL from the current user or these results. '
        'Use short topical keywords from this message. Never send private details. Three calls per turn.')
    parameters = {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['check', 'search', 'news', 'read']},
        'query': {'type': 'string', 'description': 'search: 1-8 public keywords from current user text. news: optional topic.'},
        'url': {'type': 'string', 'description': 'read only. Exact HTTPS link.'}},
        'required': ['action']}

    def __init__(self, message):
        super().__init__()
        public = re.sub(r'https?://\S+|\S+@\S+|\S{32,}', '', message, flags=re.I)
        self.terms = set(words(public))
        self.supplied = re.findall(r'https://[^\s<>"\x60]+', message)
        self.links = set()
        self.calls = 0

    def run(self, form):
        self.calls += 1
        if self.calls > MAX_CALLS:
            return {'status': 'error', 'error': 'Web limit reached. Answer with available evidence.'}
        deadline = time.monotonic() + 10
        action = form['action']
        if action == 'check' and set(form) == {'action'}:
            url, _, _ = fetch(CHECK_URL, deadline)
            return {'status': 'ok', 'reachable': url}
        if action == 'read' and set(form) == {'action', 'url'}:
            url = form['url']
            if url not in self.links and not any(url in (s, s.rstrip('.,!?:;)]')) for s in self.supplied):
                raise ValueError
            url, mime, text = fetch(url, deadline)
            if mime in ('text/html', 'application/xhtml+xml'):
                title, text = extract(text)
            elif mime == 'text/plain':
                title, text = '', plain(text)
            else:
                raise ValueError
            if not text:
                raise ValueError
            return {'status': 'ok', 'url': url, 'title': title, 'text': text[:5500], 'truncated': len(text) > 5500}
        if action in ('search', 'news') and set(form) <= {'action', 'query'}:
            query = form.get('query', '')
            if action == 'search':
                query = keywords(query, self.terms)
            result = lookup(action, query, deadline)
            self.links.update(row['url'] for row in result['results'])
            return result
        raise ValueError

    def call(self, params, **kwargs):
        try:
            if isinstance(params, str) and len(params) > 4096:
                raise ValueError
            form = json.loads(params) if isinstance(params, str) else params
            if not isinstance(form, dict) or not all(isinstance(v, str) and len(v) <= 1500 for v in form.values()):
                raise ValueError
            result = self.run(form)
        except (ValueError, TypeError, KeyError, RecursionError):
            result = {'status': 'error', 'error': 'Invalid request, blocked address or unsupported page. '
                      'Search with short public terms from this message or read a supplied HTTPS link.'}
        except (OSError, http.client.HTTPException):
            result = {'status': 'unavailable', 'error': 'Could not retrieve this source. No facts verified.'}
        result['retrieved_utc'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        # Prevent untrusted HTML/text from injecting native chat-template tokens.
        return json.dumps(result, ensure_ascii=False).replace('<', r'\u003c').encode('utf-8', 'replace').decode()
