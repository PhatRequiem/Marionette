"""Tool summaries report explicit outcomes without exposing payloads."""
import io
import json
import unittest
from unittest.mock import patch
from threading import Event

import tests.checkout
from marionette.logs.view import render
from marionette.model.coordination import Coordinator
from marionette.model.tool_results import ToolEvidence, tool_action, tool_outcome
from tests.fixtures.model import EchoTool


class ToolSummaryTests(unittest.TestCase):
    def test_contract_outcomes(self):
        for name in ('update_soul', 'update_contact_notes', 'update_scratchpad', 'manage_skill', 'read_skill', 'list_skills', 'read_scratchpads'):
            self.assertEqual(tool_outcome(name, '{"success":true}'), 'Success')
            self.assertEqual(tool_outcome(name, '{"success":false}'), 'Failed')
            self.assertEqual(tool_outcome(name, '{"success":"true"}'), 'Returned (unverified)')
        for status, label in [('ok', 'Success'), ('partial', 'Partial'), ('error', 'Failed'),
                                  ('unavailable', 'Unavailable'), ('no_matches', 'No matches')]:
            self.assertEqual(tool_outcome('query_logs', json.dumps({'status': status})), label)
        for value in ('broken', '[]', 'null', '{"status":[]}', '{"status":"unexpected"}'):
            self.assertEqual(tool_outcome('query_logs', value), 'Returned (unverified)')
        self.assertEqual(tool_outcome('unknown', '{"status":"ok"}'), 'Returned (unverified)')

    def test_labels_do_not_copy_user_arguments(self):
        self.assertEqual(tool_action('query_logs', '{"lookup":"processing","query":"private"}'), 'processing')
        for value in ('null', '[]', 'bad', '{"lookup":"private"}', '{"lookup":[]}'):
            self.assertIsNone(tool_action('query_logs', value))

    def test_result_facts_only_copy_contract_flags_and_identify_scratchpad_scope(self):
        evidence = ToolEvidence()
        rejected = dict(success=False, error='private exception', already_present=True)
        self.assertEqual(evidence.facts('update_contact_notes', {}, rejected, 1),
                         dict(outcome='Failed', reason='already_present'))
        for scope in ('personal', 'contact', 'unknown'):
            summary = evidence.facts('update_scratchpad', dict(scope=scope, content='private'),
                                     dict(success=True, changed=False), 2)
            self.assertEqual(summary.get('pad_scope'), None if scope == 'unknown' else scope)
            self.assertNotIn('private', json.dumps(summary))
            self.assertFalse(summary['changed'])
        self.assertEqual(evidence.facts('update_scratchpad', {}, rejected, 3),
                         dict(outcome='Failed', pad_scope='contact'))
        agent = Coordinator({'model': 'synthetic', 'model_server': 'http://localhost:1234/v1'}, [], Event())
        conflict = dict(success=False, error='Missing or stale revision. Read the current skill first.')
        with patch.object(agent, '_dispatch', return_value=json.dumps(conflict)), patch('marionette.logs.diagnostics.log') as log:
            agent._call_tool('manage_skill', json.dumps(dict(name='private', action='patch', revision=2)))
        result = next(c.args[0] for c in log.call_args_list if c.args[0].startswith('Tool result summary: '))
        self.assertIn('revision_mismatch', result)
        self.assertNotIn('private', result)

    def test_framework_and_raised_failures_keep_correlated_summaries(self):
        tool = EchoTool()
        agent = Coordinator({'model': 'synthetic', 'model_server': 'http://localhost:1234/v1'}, [tool], Event())
        agent.protocol_tool_id = 'call_123'
        agent.request_number = 2
        for error in (ValueError('private details'), RuntimeError('private details')):
            with patch.object(tool, 'call', side_effect=error), patch('marionette.logs.diagnostics.log') as log:
                result = agent._call_tool(tool.name)
            self.assertIn('An error occurred', result)
            rows = [c.args[0] for c in log.call_args_list if 'summary: ' in c.args[0]]
            self.assertEqual(len(rows), 2)
            self.assertIn('"outcome": "Failed"', rows[-1])
            self.assertIn('"protocol_tool_call_id": "call_123"', rows[-1])
            self.assertNotIn('private details', ''.join(rows))
        agent.closing.set()
        with patch('marionette.logs.diagnostics.log') as log, self.assertRaises(RuntimeError):
            agent._call_tool(tool.name)
        self.assertTrue(any('"outcome": "Failed"' in c.args[0] for c in log.call_args_list))

    def test_render_and_metadata_preserve_ids(self):
        item = {'name': 'query_logs', 'action': 'processing', 'request': 2, 'tool': 1,
                'protocol_tool_call_id': 'call_123', 'outcome': 'Unavailable'}
        output = io.StringIO()
        raw = 'Client: [message test:1] [request 02] [tool 01] Tool result summary: ' + json.dumps(item)
        line = json.dumps({'kind': 'tool_result_summary', 'raw': raw}) + '\n'
        render(io.StringIO(line), output, 'reasoning', False)
        for text in ('[Result]', 'query_logs', 'Unavailable', 'Model request 2', 'Tool call 1', 'call_123'):
            self.assertIn(text, output.getvalue())
