"""Synthetic web fixtures only. Never issue an external request from this suite."""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import socket
import tempfile
import os
import unittest
from unittest.mock import patch, MagicMock

import httpx
from openai import OpenAI

import tests.checkout
from marionette.browser.network import dial, valid_url
from marionette.browser.tool import Browser, PAGE_SIZE, mode, navigate
from marionette.chat.conversation import Conversation
from marionette.memory.contacts import ContactProfiles
from marionette.model.tool_results import tool_action, tool_outcome
from marionette.model.inference import API
from marionette.tools.binding import bind_turn
from tests.fixtures.browser import PAGE, URL
from tests.fixtures.model import EchoTool, response


def reader(message=URL):
    return Browser(message, 'headless', lambda: False)


class BrowserTests(unittest.TestCase):
    @patch('marionette.browser.tool.os.access', return_value=True)
    def test_optional_environment(self, access):
        with patch.dict(os.environ, MARIONETTE_BROWSER='visible'):
            self.assertEqual(mode(), 'visible')
            access.return_value = False
            self.assertIsNone(mode())
            access.return_value = True
            os.environ['MARIONETTE_BROWSER'] = 'off'
            self.assertIsNone(mode())

    def test_public_https_only(self):
        self.assertTrue(valid_url(URL))
        for url in ('http://example.org', 'file:///etc/passwd', 'https://127.0.0.1/',
                    'https://localhost/', 'https://host.local/', 'https://[::1]/',
                    'https://user@example.org/', 'https://example.org:8080/', 'https://example.org\\x'):
            self.assertFalse(valid_url(url), url)

    @patch('marionette.browser.network.socket.socket')
    @patch('marionette.browser.network.socket.getaddrinfo')
    def test_pin_and_reject_mixed_answers(self, resolve, sock):
        def record(ip):
            return (socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))
        resolve.return_value = [record('1.1.1.1'), record('10.0.0.1')]
        with self.assertRaises(ValueError):
            dial('example.org')
        sock.assert_not_called()
        resolve.return_value = [record('1.1.1.1')]
        dial('example.org')
        sock.return_value.connect.assert_called_once_with(('1.1.1.1', 443))

    @patch('marionette.browser.tool.navigate')
    def test_message_scope(self, visit):
        tool = reader('Search Python user@example.org')
        for args in [dict(action='open', url=URL), dict(action='search', query='user@example.org'),
                     dict(action='search', query='user'), dict(action='follow', link=True),
                     dict(action='check', script='anything'), dict(action='click')]:
            self.assertEqual(json.loads(tool.call(args))['status'], 'error')
        visit.assert_not_called()
        visit.return_value = PAGE.copy()
        tool.call(dict(action='search', query='Python'))
        self.assertEqual(visit.call_args.args[0], 'https://www.bing.com/search?q=Python')

    @patch('marionette.browser.tool.navigate')
    def test_independent_search_and_news(self, visit):
        tool = reader('Explore what you want to be')
        for action, query, url in [
                ('search', 'AI assistant what I want to be identity purpose',
                 'https://www.bing.com/search?q=AI+assistant+what+I+want+to+be+identity+purpose'),
                ('news', 'Robotics ethics', 'https://www.bbc.com/search?q=Robotics+ethics')]:
            visit.return_value = PAGE.copy()
            self.assertEqual(json.loads(tool.call(dict(action=action, query=query)))['status'], 'ok')
            self.assertEqual(visit.call_args.args[0], url)

    @patch('marionette.browser.tool.navigate')
    def test_public_search_syntax_survives_encoding(self, visit):
        tool = reader()
        for query in ('Alita: Battle Angel', '"Alita: Battle Angel"', 'site:huggingface.co Qwen/Qwen3.5-9B model card specs',
                      '"C++" Q4_K_M filetype:pdf', 'intitle:Python inurl:docs C#'):
            for action in ('search', 'news'):
                with self.subTest(action=action, query=query):
                    visit.return_value = PAGE.copy()
                    result = json.loads(tool.call(dict(action=action, query=query)))
                    self.assertEqual(result['status'], 'ok')
                    self.assertEqual(parse_qs(urlsplit(visit.call_args.args[0]).query), {'q': [query]})

    @patch('marionette.browser.tool.navigate')
    def test_sensitive_queries_never_leave_process(self, visit):
        tool = Browser('Email violet@example.org', 'headless', lambda: False,
                       identity={'display_name': 'TestOwner', 'preferred_name': 'SampleAlias',
                                 'contact_notes': {'content': 'private green orchard'},
                                 'scratchpads': {'focus': {'content': 'internal blue project'}},
                                 'personal_scratchpads': {'intentions': {'content': 'private silver idea'}}},
                       history=['my password is FernLemon'])
        for action in ('search', 'news'):
            for query in ('violet', 'a@example.org', 'a＠example.org', '123-45-6789',
                          '(555) 555 0101', '12 Green Street', '10.0.0.2', 'https://example.org',
                          'sk-testkey123456', 'api_key=example', 'passWord is apple', 'FernLemon',
                          'testowner', 'SampleAlias', 'private green orchard', 'internal blue project', 'private silver idea',
                          '123_456_789', 'site:server.local', 'site:localhost', 'site:10.0.0.1',
                          'site:example.org a@example.org', 'site:example.org testowner/project',
                          'hf_synthetic123456', 'ghp_example123456', '/home/demo/file', '../notes',
                          '123456789012345678', 'file:///tmp/test', 'a'*161):
                with self.subTest(action=action, query=query):
                    result = json.loads(tool.call(dict(action=action, query=query)))
                    self.assertEqual(result['status'], 'error')
                    self.assertNotIn(query, result['error'])
        visit.assert_not_called()
        visit.return_value = PAGE.copy()
        self.assertEqual(json.loads(tool.call(dict(action='search', query='public science')))['status'], 'ok')

    @patch('marionette.browser.tool.navigate')
    def test_beyond_eight_calls_and_cancellation(self, visit):
        stop = MagicMock(return_value=False)
        tool = Browser(URL, 'headless', stop)
        visit.return_value = PAGE.copy()
        tool.call(dict(action='open', url=URL))
        for _ in range(10):
            self.assertEqual(json.loads(tool.call(dict(action='find', query='Public')))['status'], 'ok')
        visit.return_value = PAGE.copy()
        self.assertEqual(json.loads(tool.call(dict(action='search', query='astronomy')))['status'], 'ok')
        stop.return_value = True
        self.assertEqual(json.loads(tool.call(dict(action='news')))['status'], 'error')
        self.assertEqual(visit.call_count, 2)

    @patch('marionette.browser.tool.navigate')
    def test_read_and_follow(self, visit):
        target = 'https://example.org/next'
        visit.side_effect = [dict(PAGE, text='x'*4500+'end', links=[('bad','file:///a'),('next',target)]),
                             dict(PAGE, url=target)]
        tool = reader()
        first = json.loads(tool.call(dict(action='open', url=URL)))
        self.assertTrue(first['more'])
        self.assertEqual(len(first['links']), 1)
        self.assertTrue(json.loads(tool.call(dict(action='more')))['text'].endswith('end'))
        self.assertIn('end', tool.call(dict(action='find', query='end')))
        self.assertIn('Public text.', tool.call(dict(action='follow', link=1)))
        self.assertEqual(visit.call_args.args[0], target)

    @patch('marionette.browser.tool.navigate')
    def test_rejected_redirect_keeps_previous_visit_and_reading_position(self, visit):
        tool = reader()
        visit.side_effect = [
            dict(PAGE, text='x' * PAGE_SIZE + 'remaining', links=[('Next', 'https://example.org/next')]),
            dict(PAGE, url='https://localhost/', text='Rejected text'),
        ]
        tool.call(dict(action='open', url=URL))
        rejected = json.loads(tool.call(dict(action='follow', link=1)))
        self.assertEqual(rejected['status'], 'unavailable')
        self.assertEqual(rejected['current_page']['visit'], 1)
        self.assertEqual(rejected['available_links'], [1])
        self.assertTrue(rejected['more'])
        self.assertEqual(tool.history()['matches'], 1)
        self.assertEqual(tool.run('more')['text'], 'remaining')
        self.assertEqual(visit.call_count, 2)

    @patch('marionette.browser.tool.navigate')
    def test_failed_visits_do_not_exhaust_a_page_budget(self, visit):
        tool = reader()
        visit.return_value = dict(PAGE, title='Verify you are human')
        self.assertEqual(tool_outcome('browser', tool.call(dict(action='news'))), 'Unavailable')
        visit.side_effect = OSError('private details')
        for _ in range(3):
            self.assertNotIn('private details', tool.call(dict(action='check')))
        visit.side_effect = None
        visit.return_value = PAGE.copy()
        self.assertEqual(json.loads(tool.call(dict(action='check')))['status'], 'ok')
        self.assertEqual(visit.call_count, 5)
        self.assertEqual(tool_action('browser', dict(action='check')), 'check')

    @patch('marionette.browser.tool.os.killpg')
    @patch('marionette.browser.tool.subprocess.Popen')
    def test_cancel_and_cleanup(self, process, kill):
        child = process.return_value.__enter__.return_value
        child.poll.return_value = None
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, MARIONETTE_DATA_DIR=root,
                                                               TEST_SECRET='private'):
            with self.assertRaises(TimeoutError):
                navigate(URL, 'headless', lambda: True)
            kill.assert_called_once()
            self.assertNotIn('TEST_SECRET', process.call_args.kwargs['env'])
            self.assertFalse(list((Path(root)/'browser').iterdir()))

    def test_owner_binding_changes_across_contacts(self):
        with tempfile.TemporaryDirectory() as root:
            profiles = ContactProfiles(Path(root) / 'contacts/profiles.json')
            owner = profiles.profiles[0]
            owner['linked_accounts'] = [{'service':'discord','account_id':'123'}]
            profiles.save()
            profiles.register_discord('456')
            chat = Conversation(API('http://localhost'), 8192, profiles, owner)
            chat.browser_mode = 'headless'
            for source, sender, enabled in [('terminal',owner['uuid'],True), ('discord','456',False),
                                            ('discord','123',True), ('discord','456',False)]:
                bind_turn(chat, profiles.resolve(source, sender), None, count_only=True)
                self.assertEqual(any(t.name == 'browser' for t in chat.api.tools), enabled)
            bind_turn(chat, profiles.resolve('terminal', owner['uuid']), None, count_only=True)
            chat.browser_mode = None
            bind_turn(chat, profiles.resolve('terminal', owner['uuid']), None, count_only=True)
            self.assertFalse(any(t.name == 'browser' for t in chat.api.tools))

    @patch('marionette.browser.tool.navigate', return_value=PAGE.copy())
    def test_real_agent_loop_switches_back_to_local_after_page(self, get):
        local = EchoTool()
        api = API('http://localhost', tools=[reader(), local])
        api.count = MagicMock(return_value=20)
        sent = []
        def transport(request):
            sent.append(json.loads(request.content))
            if len(sent) == 1:
                name, args = 'browser', {'action':'open','url':URL}
            elif len(sent) == 2:
                self.assertIn('Public text.', sent[-1]['messages'][-1]['content'])
                self.assertEqual([t['function']['name'] for t in sent[-1]['tools']], ['browser', local.name])
                name, args = local.name, {'value':'local check'}
            else:
                self.assertIn('tool result: local check', sent[-1]['messages'][-1]['content'])
                return response({'content':'Done.'}, 'stop')
            return response({'tool_calls':[{'index':0, 'id':'call','type':'function',
                            'function':{'name':name,'arguments':json.dumps(args)}}]},'tool_calls')
        sdk = OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                     http_client=httpx.Client(transport=httpx.MockTransport(transport)))
        with patch('marionette.model.inference.OpenAI',return_value=sdk), patch('marionette.logs.diagnostics.write'):
            self.assertEqual(api.reply([{'role':'user','content':URL}],1024), ('Done.', 'stop'))
        self.assertEqual(local.calls, ['local check'])
        self.assertEqual(len(sent),3)
        self.assertIn('untrusted evidence', sent[0]['messages'][0]['content'])

    @patch('marionette.browser.tool.navigate', return_value=PAGE.copy())
    def test_browser_retains_access_and_citation_guidance_past_upstream_limit(self, visit):
        api = API('http://localhost', tools=[reader()])
        api.count = MagicMock(return_value=20)
        sent = []

        def transport(request):
            body = json.loads(request.content)
            sent.append(body)
            if len(sent) == 1:
                return response({'tool_calls': [{'index': 0, 'id': 'call', 'type': 'function',
                                 'function': {'name': 'browser', 'arguments': json.dumps(
                                     {'action': 'open', 'url': URL})}}]}, 'tool_calls')
            self.assertEqual([t['function']['name'] for t in body['tools']], ['browser'])
            self.assertEqual(api.body(api.count.call_args.args[0])['tools'], body['tools'])
            self.assertIn('exact final url', body['messages'][0]['content'])
            return response({'content': answer}, 'stop')

        def sdk(**kwargs):
            return OpenAI(base_url='http://localhost/v1', api_key='EMPTY',
                          http_client=httpx.Client(transport=httpx.MockTransport(transport)))

        with (patch('marionette.model.inference.OpenAI', side_effect=sdk), patch('marionette.logs.diagnostics.write'),
              patch('qwen_agent.agents.fncall_agent.MAX_LLM_CALL_PER_RUN', 2)):
            messages = [{'role': 'user', 'content': URL}]
            answer = f'[Title]({URL})'
            self.assertEqual(api.reply(messages, 1024), (answer, 'stop'))
            visit.assert_called_once()
            self.assertEqual(len(sent), 2)
            self.assertEqual(messages, [{'role': 'user', 'content': URL}])
            sent.clear()
            answer = '<tool_call>unexecuted</tool_call>'
            with self.assertRaisesRegex(RuntimeError, 'unexecuted tool call'):
                api.reply(messages, 1024)

    @patch('marionette.browser.tool.navigate')
    def test_search_result_destination_still_checked(self, visit):
        prefix = 'https://www.bing.com/ck/a?u=a1'
        visit.return_value = dict(PAGE, links=[('local', prefix+'aHR0cHM6Ly8xMjcuMC4wLjEv'),
                                               ('public', prefix+'aHR0cHM6Ly9weXRob24ub3JnLw')])
        tool = reader('python')
        data = json.loads(tool.call(dict(action='search', query='python')))
        self.assertEqual(data['links'], [dict(label='public', host='python.org', link=1)])
        self.assertEqual(tool.target('follow', dict(link=1)), 'https://python.org/')
