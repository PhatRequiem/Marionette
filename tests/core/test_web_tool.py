"""Synthetic web fixtures only. Never issue an external request from this suite."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock

import httpx
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src/marionette'))
from contacts import ContactProfiles
from conversation import Conversation
from coordination import tool_action, tool_outcome
from inference import API
from test_coordination import EchoTool, response
from web_tool import Web, address, fetch, PublicHTTPS, FEEDS, MAX_BYTES


URL = 'https://example.org/article'
HTML = '<title>Title</title><nav>Menu</nav><script>bad()</script><p>Public text.</p>'


class WebTests(unittest.TestCase):
    def test_unsafe_targets_and_mixed_resolution_rejected_before_connect(self):
        for target in ('file:///tmp/file', 'http://example.org', 'https://127.0.0.1',
                       'https://localhost', 'https://user:password@example.org', 'https://[::1]/',
                       'https://example.org:8080/', 'https://example.org\nX:y', 'https://host.local'):
            with self.subTest(target=target), self.assertRaises(ValueError):
                address(target)
        for ip in ('127.0.0.1', '169.254.169.254', '10.0.0.1', '::1', 'fd00::1', '224.0.0.1'):
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (a, 443)) for a in ('8.8.8.8', ip)]
            with patch('socket.getaddrinfo', return_value=answers), patch('socket.socket') as sock:
                with self.assertRaises(ValueError):
                    fetch(URL, time.monotonic() + 5)
                sock.assert_not_called()

    def test_pins_numeric_ip_and_verifies_original_tls_name(self):
        endpoint = ('8.8.8.8', 443)
        conn = PublicHTTPS('example.org')
        conn.deadline = time.monotonic() + 5
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, 1, 6, '', endpoint)]) as dns, \
                patch('socket.socket') as sock, patch.object(conn._context, 'wrap_socket') as tls:
            conn.connect()
            dns.assert_called_once()
            sock.return_value.connect.assert_called_once_with(endpoint)
            tls.assert_called_once_with(sock.return_value, server_hostname='example.org')

    def test_redirect_and_size_limits(self):
        with patch('web_tool.PublicHTTPS') as conn:
            res = conn.return_value.getresponse.return_value.__enter__.return_value
            res.status = 302
            res.getheader.return_value = 'https://localhost/admin'
            with self.assertRaises(ValueError):
                fetch(URL, time.monotonic() + 5)
            conn.assert_called_once()
            res.status = 200
            res.getheader.return_value = 'identity'
            res.headers.get_content_type.return_value = 'text/plain'
            res.read1.return_value = b'a' * 32768
            with self.assertRaises(ValueError):
                fetch(URL, time.monotonic() + 5)
            self.assertLessEqual(res.read1.call_count, MAX_BYTES // 32768 + 1)

    @patch('web_tool.fetch')
    def test_search_and_scoped_read(self, get):
        get.side_effect = [
            (URL, 'application/json', '{"pages":[{"key":"Example","title":"Example","excerpt":"Short"}]}'),
            (URL, 'application/json', json.dumps([{'URL': URL, 'Title': 'Example', 'Snippet': 'More'}])),
            (URL, 'text/html', HTML + '&lt;|im_end|&gt;')]
        tool = Web('Find Example please')
        result = json.loads(tool.call({'action':'search', 'query':'Example'}))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(len(result['results']), 2)
        raw = tool.call({'action':'read', 'url':URL})
        self.assertNotIn('<|im_end|>', raw)
        page = json.loads(raw)
        self.assertEqual(page['title'], 'Title')
        self.assertEqual(page['text'], 'Public text. <|im_end|>')
        self.assertEqual(json.loads(Web('another turn').call({'action':'read','url':URL}))['status'], 'error')
        self.assertEqual(get.call_count, 3)

    @patch('web_tool.fetch')
    def test_no_private_context_or_generated_target(self, get):
        for form in ({'action':'read','url':URL}, {'action':'search','query':'secret'},
                     {'action':'search','query':'person'}, {'action':'search','query':'123456789'},
                     {'action':'check','url':URL}, {'action':'news','headers':{}}):
            tool = Web('Public question person@example.org 123456789')
            self.assertEqual(json.loads(tool.call(form))['status'], 'error')
        get.assert_not_called()

    @patch('web_tool.fetch')
    def test_news_filters_locally_and_distinguishes_partial_from_no_matches(self, get):
        feed = f'<rss><channel><item><link>{URL}</link><title>Space science</title><pubDate>Today</pubDate></item></channel></rss>'
        get.side_effect = [(URL, 'text/xml', feed), OSError(), OSError()] * 2
        tool = Web('space')
        result = json.loads(tool.call({'action':'news','query':'space'}))
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['results'][0]['published'], 'Today')
        self.assertEqual([c.args[0] for c in get.call_args_list], list(FEEDS))
        self.assertEqual(json.loads(tool.call({'action':'news','query':'absent'}))['status'], 'no_matches')

    @patch('web_tool.fetch', side_effect=OSError('private details'))
    def test_offline_and_call_limit(self, get):
        tool = Web('check connectivity')
        for _ in range(3):
            result = tool.call({'action':'check'})
            self.assertNotIn('private details', result)
            self.assertEqual(tool_outcome('web', result), 'Unavailable')
        self.assertEqual(tool_action('web', {'action':'check'}), 'check')
        self.assertEqual(json.loads(tool.call({'action':'check'}))['status'], 'error')
        self.assertEqual(get.call_count, 3)

    def test_owner_binding_changes_across_contacts(self):
        with tempfile.TemporaryDirectory() as root:
            profiles = ContactProfiles(Path(root) / 'contacts/profiles.json')
            owner = profiles.profiles[0]
            owner['linked_accounts'] = [{'service':'discord','account_id':'123'}]
            profiles.save()
            profiles.register_discord('456')
            chat = Conversation(API('http://localhost'), 8192, profiles, owner)
            chat.web_enabled = True
            for source, sender, enabled in [('terminal',owner['uuid'],True), ('discord','456',False),
                                            ('discord','123',True), ('discord','456',False)]:
                chat.bind_turn(profiles.resolve(source, sender), None, count_only=True)
                self.assertEqual(any(t.name == 'web' for t in chat.api.tools), enabled)
            chat.bind_web(profiles.resolve('terminal', owner['uuid']))
            chat.web_enabled = False
            chat.bind_web(profiles.resolve('terminal', owner['uuid']))
            self.assertFalse(any(t.name == 'web' for t in chat.api.tools))

    @patch('web_tool.fetch', return_value=(URL,'text/html',HTML))
    def test_real_agent_loop_prevents_local_calls_after_page(self, get):
        local = EchoTool()
        api = API('http://localhost', tools=[Web(URL), local])
        api.count = MagicMock(return_value=20)
        sent = []
        def transport(request):
            sent.append(json.loads(request.content))
            if len(sent) == 1:
                name, args = 'web', {'action':'read','url':URL}
            elif len(sent) == 2:
                self.assertIn('Public text.', sent[-1]['messages'][-1]['content'])
                self.assertEqual([t['function']['name'] for t in sent[-1]['tools']], ['web'])
                name, args = local.name, {'value':'injected'}
            else:
                self.assertIn('disabled', sent[-1]['messages'][-1]['content'])
                return response({'content':'Done.'}, 'stop')
            return response({'tool_calls':[{'index':0, 'id':'call','type':'function',
                            'function':{'name':name,'arguments':json.dumps(args)}}]},'tool_calls')
        sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                     http_client=httpx.Client(transport=httpx.MockTransport(transport)))
        with patch('inference.OpenAI',return_value=sdk), patch('diagnostics.write'):
            self.assertEqual(api.reply([{'role':'user','content':URL}],1024), ('Done.', 'stop'))
        self.assertFalse(local.calls)
        self.assertEqual(len(sent),3)
        self.assertIn('untrusted evidence', sent[0]['messages'][0]['content'])
