"""Turn-scoped, owner-only interface to an isolated Selenium Chromium reader."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, quote_plus, urlsplit

from qwen_agent.tools import BaseTool

from browser_network import valid_url

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / 'runtime/browser/bin/python'
DRIVER = Path(__file__).with_name('browser_driver.py')
PAGE_SIZE = 4000


def mode():
    setting = os.environ.get('MARIONETTE_BROWSER', 'headless')
    if setting not in ('headless', 'visible'):
        return None
    if all(os.access(path, os.X_OK) for path in (PYTHON, '/usr/bin/chromedriver', '/usr/lib/chromium/chromium')):
        return setting
    return None


def navigate(url, display, cancelled):
    """Keep driver dependencies, credentials, browser state and IPC outside model control."""
    root = Path(os.environ.get('MARIONETTE_DATA_DIR', ROOT / 'data')) / 'browser'
    if root.is_symlink():
        raise ValueError
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Chromium IPC sockets have a short Unix path limit independent of profile location.
    with (tempfile.TemporaryDirectory(dir=root, prefix='session-') as directory,
          tempfile.TemporaryDirectory(dir='/tmp', prefix='nette-') as ipc):
        env = dict(PATH='/usr/bin', LANG='C.UTF-8', HOME=directory, TMPDIR=ipc,
                   SE_OFFLINE='true', MARIONETTE_BROWSER=display)
        if display == 'visible':
            for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'XAUTHORITY'):
                if key in os.environ:
                    env[key] = os.environ[key]
        with subprocess.Popen([str(PYTHON), '-E', '-s', '-B', str(DRIVER)], cwd=directory,
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True) as child:
            try:
                payload = json.dumps({'url': url}).encode()
                deadline = time.monotonic() + 30
                while not cancelled() and time.monotonic() < deadline:
                    try:
                        output, _ = child.communicate(payload, timeout=.2)
                        if child.returncode:
                            raise OSError
                        return json.loads(output)
                    except subprocess.TimeoutExpired:
                        payload = None
                raise TimeoutError
            finally:
                if child.poll() is None:
                    # Include only this invocation's driver and browser on cancellation.
                    try:
                        os.killpg(child.pid, signal.SIGTERM)
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass


def search_destination(href):
    """Prefer the linked publisher over Bing's temporary redirect URL."""
    if href.startswith('https://www.bing.com/ck/a?'):
        encoded = parse_qs(urlsplit(href).query).get('u', [''])[0]
        if encoded.startswith('a1'):
            try:
                return base64.urlsafe_b64decode(encoded[2:] + '===').decode()
            except ValueError:
                return ''
    return href


def terms(text):
    return re.findall(r'[^\W_]+', text.casefold())


def clean(text):
    return re.sub(r'[\x00-\x1f\x7f-\x9f]+', ' ', text).strip()


class Browser(BaseTool):
    name = 'browser'
    description = (
        'For research, call read_skill with name chromium-browser first, before calling this tool. '
        'Read public websites through Chromium. check tests live HTTPS. search uses public keywords '
        'from this user message. news opens BBC headlines or searches BBC. open takes a supplied HTTPS '
        'URL. follow opens a numbered link from a result. more continues reading. find locates text. '
        'Use only for requested public information. Never send private information.')
    parameters = {'type': 'object', 'properties': {
        'action': {'type': 'string', 'enum': ['check', 'search', 'news', 'open', 'follow', 'more', 'find']},
        'query': {'type': 'string', 'description': 'search or news keywords, or text to find.'},
        'url': {'type': 'string', 'description': 'open only. Exact HTTPS URL supplied by the sender.'},
        'link': {'type': 'integer', 'description': 'follow only. Number from links.'}},
        'required': ['action']}

    def __init__(self, message, display, cancelled):
        super().__init__()
        self.display = display
        self.cancelled = cancelled
        self.allowed = set(terms(re.sub(r'https?://\S+|\S+@\S+|\S{32,}', '', message, flags=re.I)))
        self.urls = re.findall(r'https://[^\s<>"\x60]+', message)
        self.links = {}
        self.page = None
        self.offset = 0
        self.calls = self.loads = 0

    def target(self, action, args):
        if action == 'check' and not args:
            return 'https://www.wikipedia.org/'
        if action == 'news' and not set(args) - {'query'} and set(terms(args.get('query', ''))) <= {
                'latest', 'current', 'breaking', 'world', 'news', 'headlines', 'today', 'top'}:
            return 'https://www.bbc.com/news'
        if action in ('search', 'news') and set(args) == {'query'}:
            tokens = terms(args['query'])
            if not 1 <= len(tokens) <= 8 or any(t not in self.allowed or len(t) > 24
                                                or re.search(r'\d{7}', t) for t in tokens):
                raise ValueError
            base = 'https://www.bbc.com/search?q=' if action == 'news' else 'https://www.bing.com/search?q='
            return base + quote_plus(' '.join(tokens))
        if action == 'open' and set(args) == {'url'}:
            url = args['url']
            if url in self.links.values() or any(url in (u, u.rstrip('.,!?:;)]')) for u in self.urls):
                return url
        if action == 'follow' and set(args) == {'link'} and type(args['link']) is int:
            return self.links[args['link']]
        raise ValueError

    def run(self, action, **args):
        self.calls += 1
        if self.calls > 8 or self.cancelled():
            return {'status': 'error', 'error': 'Stop browsing. Answer with existing evidence.'}
        if action == 'more' and not args and self.page:
            if self.offset >= len(self.page['text']):
                return {'status': 'no_matches', 'error': 'End of extracted text.'}
        elif action == 'find' and set(args) == {'query'} and args['query'] and self.page:
            match = re.search(re.escape(args['query']), self.page['text'], re.I)
            if not match:
                return {'status': 'no_matches'}
            self.offset = max(0, match.start() - 300)
        else:
            url = self.target(action, args)
            if not valid_url(url):
                raise ValueError
            if self.loads >= 4:
                return {'status': 'error', 'error': 'Page limit reached. Use existing evidence.'}
            self.loads += 1
            page = navigate(url, self.display, self.cancelled)
            if 'error' in page or not valid_url(page['url']):
                raise OSError
            if re.search(r'captcha|verify you are human|unusual traffic|verifying you.re not a bot|403 - forbidden|just a moment',
                         page['title'] + '\n' + page['text'][:400], re.I):
                return {'status': 'unavailable', 'error': 'Site blocked or challenged this visit. Stop here.'}
            if action == 'check':
                return {'status': 'ok', 'reached': page['url']}
            self.page = page
            self.offset = 0
            labels = []
            for label, href in page['links']:
                if action == 'search':
                    href = search_destination(href)
                if not valid_url(href) or href.split('#')[0] == page['url'].split('#')[0]:
                    continue
                number = len(self.links) + 1
                self.links[number] = href
                labels.append({'link': number, 'label': clean(label)[:110], 'host': urlsplit(href).hostname})
                if len(labels) == 15:
                    break
            self.page['links'] = labels
            self.page['text'] = clean(page['text'])
            self.page['retrieved_utc'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        result = dict(self.page, status='ok')
        result['text'] = self.page['text'][self.offset:self.offset + PAGE_SIZE]
        self.offset += len(result['text'])
        result['more'] = self.offset < len(self.page['text'])
        return result

    def call(self, params, **kwargs):
        try:
            if isinstance(params, str) and len(params) > 4096:
                raise ValueError
            form = json.loads(params) if isinstance(params, str) else params
            result = self.run(**form)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            result = {'status': 'error', 'error': 'Use public keywords from this message, a supplied HTTPS URL or a returned link number.'}
        except (OSError, subprocess.SubprocessError):
            result = {'status': 'unavailable', 'error': 'Chromium could not read this page. No information verified.'}
        return json.dumps(result, ensure_ascii=False).replace('<', r'\u003c').encode('utf-8', 'replace').decode()
