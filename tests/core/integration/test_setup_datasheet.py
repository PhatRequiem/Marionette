"""Synthetic startup observations; never mutate the real setup datasheet."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tests.checkout
from marionette import setup_datasheet as sheet


class DatasheetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'setup.md'
        self.original = 'operator introduction\n'+sheet.START+'\nold facts\n'+sheet.END+'\noperator conclusion\n'
        self.path.write_text(self.original)

    def test_first_refresh_publishes_a_private_report_without_a_template(self):
        path = self.path.parent / 'new data' / 'setup-datasheet.md'
        sheet.update(path, 'starting', {})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertIn('Startup status: **starting**', path.read_text())
        sheet.update(path, 'ready', {}, capacity=8192)
        self.assertIn('Startup status: **ready**', path.read_text())
        self.assertEqual(path.read_text().count(sheet.START), 1)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_creation_does_not_overwrite_a_concurrent_report(self):
        path = self.path.parent / 'new.md'
        publish = sheet.os.link

        def another_writer(temporary, destination):
            destination.write_text('operator edit')
            publish(temporary, destination)

        with patch.object(sheet.os, 'link', side_effect=another_writer):
            with self.assertRaises(FileExistsError):
                sheet.update(path, 'ready', {})
        self.assertEqual(path.read_text(), 'operator edit')
        self.assertEqual(set(path.parent.iterdir()), {path, self.path})

    def test_runtime_fields_and_context_refresh_preserve_operator_text(self):
        facts = {}
        for line in ('llama_model_loader: - kv 1: general.name str = Synthetic Model',
                     'print_info: file type   = Q4_K - Medium',
                     'main: build = 12211 (7d7f02875)',
                     'llama_model_load_from_file_impl: using device Vulkan0 (Synthetic GPU) (0000:03:00.0) - 100 MiB free',
                     'load_tensors: offloaded 33/33 layers to GPU',
                     'llama_context: n_ctx_seq = 8192',
                     'top_k = 20, top_p = 0.950, min_p = 0.000, temp = 1.000'):
            sheet.observe(line, facts)
        sheet.update(self.path,'ready',facts,capacity=8192)
        result=self.path.read_text()
        self.assertTrue(result.startswith('operator introduction\n'))
        self.assertTrue(result.endswith('\noperator conclusion\n'))
        for value in ('Synthetic Model','Q4_K - Medium','Synthetic GPU','33/33','12211','4096 tokens'):
            self.assertIn(value,result)
        self.assertIn('1024 tokens',result)
        sheet.update(self.path,'ready',{},capacity=65536)
        self.assertNotIn('Synthetic Model',self.path.read_text())
        self.assertIn('| Model name | Unverified |',self.path.read_text())

    def test_truncated_metadata_and_source_precision_do_not_mask_loaded_weights(self):
        facts = {}
        sheet.observe('llama_model_loader: general.name str = Long mode...', facts)
        sheet.observe('print_info: general.name = Long model-BF16', facts)
        sheet.observe('print_info: file type = Q4_K - Medium', facts)
        details = sheet.configuration([], {'model_path': '/private/model-Q4_K_M.gguf'})
        report = sheet.render('ready', facts, details=details)
        self.assertIn('| Model name | Long model-BF16 |', report)
        self.assertIn('| Weight precision | Q4_K - Medium |', report)
        self.assertIn('| Loaded model file | model-Q4_K_M.gguf |', report)
        self.assertNotIn('/private/', report)

    def test_failure_pending_and_conflicts_never_reuse_verified_values(self):
        facts={}
        sheet.observe('print_info: general.name = First',facts)
        sheet.observe('print_info: general.name = Second',facts)
        sheet.update(self.path,'ready',facts,capacity=8192)
        self.assertIn('Conflicting observations',self.path.read_text())
        for status in ('starting','failed'):
            sheet.update(self.path,status,facts)
            self.assertNotIn('First',self.path.read_text())
            self.assertNotIn('Passed',self.path.read_text())
            self.assertIn(f'**{status}**',self.path.read_text())

    def test_escaping_and_unrecognized_lines(self):
        facts={}
        sheet.observe('Client: Message input: private conversation',facts)
        sheet.observe('a'*5000,facts)
        self.assertEqual(facts,{})
        sheet.observe('print_info: general.name = <script>|[link](url)',facts)
        sheet.update(self.path,'ready',facts,capacity=8192)
        result=self.path.read_text()
        self.assertNotIn('<script>',result)
        self.assertNotIn('[link]',result)
        self.assertIn('&#124;',result)

    def test_atomic_failure_and_invalid_markers_preserve_file(self):
        with patch.object(sheet.os,'replace',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError): sheet.update(self.path,'ready',{})
        self.assertEqual(self.path.read_text(),self.original)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])
        for text in ('no markers',sheet.END+sheet.START,self.original+sheet.START):
            self.path.write_text(text)
            with self.assertRaises(ValueError): sheet.update(self.path,'starting',{})
            self.assertEqual(self.path.read_text(),text)
        link=self.path.parent/'link.md';link.symlink_to(self.path)
        with self.assertRaises(ValueError): sheet.update(link,'starting',{})

    def test_session_startup_failure_clears_prior_report(self):
        from marionette import session
        sheet.update(self.path,'ready',{'Model name': {'Old model'}},capacity=8192)
        with patch.dict('os.environ',{'MARIONETTE_SETUP_DATASHEET_PATH':str(self.path)}), \
             patch.object(session.subprocess,'Popen',side_effect=OSError('synthetic launch failure')), \
             patch.object(session.diagnostics,'log'):
            with self.assertRaises(OSError): session.run(['synthetic-server'])
        self.assertIn('Startup status: **failed**',self.path.read_text())
        self.assertNotIn('Old model',self.path.read_text())

    def test_bad_document_does_not_hide_startup_error(self):
        from marionette import session
        self.path.write_text('operator text without markers')
        with patch.dict('os.environ',{'MARIONETTE_SETUP_DATASHEET_PATH':str(self.path)}), \
             patch.object(session.subprocess,'Popen',side_effect=OSError('original error')), \
             patch.object(session.diagnostics,'log') as logged:
            with self.assertRaisesRegex(OSError,'original error'): session.run(['synthetic-server'])
        self.assertEqual(self.path.read_text(),'operator text without markers')
        self.assertTrue(any('Setup datasheet update failed' in c.args[0] for c in logged.call_args_list))


    def test_effective_settings_and_configured_fallback_are_distinct(self):
        details = sheet.configuration(['runtime', '--temp', '1', '--temp=0.7', '--cache-ram', '5120', '--reasoning', 'on'],
            {'default_generation_settings': {'params': {'top_k': 20, 'temperature': 999, 'temp': 0.8}}},
            'unrelated output\nversion: 12211 (7d7f02875)\n')
        self.assertEqual(details['Sampling temp'], ('0.8', 'Server defaults (/props)'))
        self.assertEqual(details['Prompt cache limit (MiB)'][0], '5120')
        self.assertIn('12211', details['Runtime version'][0])
        fallback = sheet.configuration(['runtime','--temp','1','--temp=0.7'], {})
        self.assertEqual(fallback['Sampling temp'][0], '0.7')
        report = sheet.render('ready',{'Sampling temp': {'0.9'}},capacity=8192,details=fallback)
        self.assertIn('| Temperature | 0.9 | Runtime output |',report)
        self.assertNotIn('999',sheet.render('ready',{},details=details))

    def test_application_tools_and_interfaces_are_truthful_and_private(self):
        from types import SimpleNamespace
        from marionette.persistence.storage import Store
        store=Store(None);self.addCleanup(store.close)
        api=SimpleNamespace(tools=(SimpleNamespace(name='update_soul'),))
        conversation=SimpleNamespace(contact_notes=object(),soul=object())
        details=sheet.application(api,conversation,store,True)
        self.assertEqual(details['Registered tools'][0],'update_soul')
        self.assertEqual(details['Contact notes'][0], 'Enabled')
        self.assertNotIn('Tool: update_contact_notes', details)
        self.assertEqual(details['Tool: update_soul'], ('Available', sheet.REGISTRY['update_soul'].purpose))
        self.assertEqual(details['Discord'][0],'Offline')
        self.assertEqual(details['Diagnostic limit'][0],'500000000 bytes')
        sheet.update(self.path,'ready',{},capacity=8192,details=details)
        self.assertIn('| Terminal | Initialized |',self.path.read_text())
        self.assertIn('| Log access | Not connected |',self.path.read_text())
        self.assertNotIn(str(self.path.parent),self.path.read_text())
        api.tools=()
        details=sheet.application(api,SimpleNamespace(contact_notes=None,soul=None),None,False)
        self.assertEqual(details['Registered tools'][0],'None')
        self.assertEqual(details['Conversation storage'][0],'Not attached')
        self.assertEqual(details['Discord bridge'][0],'Disabled')


class RefreshTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import sqlite3
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.path=self.root/'setup.md'
        self.path.write_text('intro\n'+sheet.START+'\nold\n'+sheet.END+'\nend\n')
        self.database=self.root/'conversations/test.sqlite3';self.database.parent.mkdir()
        sqlite3.connect(self.database).close()
        self.c=SimpleNamespace(api=SimpleNamespace(tools=(),json=Mock(return_value={'default_generation_settings':{'params':{'temp':0.8}}})),
            capacity=8192,epoch='initial',store=None,contact_notes=None,soul=None,
            discord_control=Mock(),finish_preparation=Mock())
        self.c.discord_control.observed_state.return_value='Not observed running'
        self.controller=sheet.SetupRefresh(self.path,{}, {},self.c,True,['runtime','--temp','1'])
        self.addCleanup(patch.stopall)
        patch('marionette.logs.diagnostics.log').start()

    def test_events_and_manual_refresh_skip_unchanged_state_and_remove_old_tools(self):
        from types import SimpleNamespace
        self.assertEqual(self.controller.refresh(reason='startup'),'updated')
        original=self.path.read_bytes()
        for _ in range(3):
            self.controller.signal()
            self.assertEqual(self.controller.refresh(),'unchanged')
        self.assertEqual(self.path.read_bytes(),original)
        self.c.discord_control.observed_state.return_value='Running';self.controller.signal()
        self.assertEqual(self.controller.refresh(),'updated')
        self.assertIn('| Discord | Running |',self.path.read_text())
        self.c.api.tools=(SimpleNamespace(name='synthetic_tool'),)
        self.controller.refresh()
        self.assertIn('| Tool: synthetic_tool | Available | Registered tool |', self.path.read_text())
        self.assertIn('| Log access | Unverified |', self.path.read_text())
        self.c.api.tools=();self.controller.refresh()
        self.assertNotIn('Tool: synthetic_tool',self.path.read_text())
        self.assertEqual(self.controller.refresh(force=True),'updated')
        self.assertIn('| Temperature | 0.8 | Server defaults (/props)',self.path.read_text())

    def test_refresh_tracks_effective_tools_when_components_stay_enabled(self):
        from types import SimpleNamespace
        notes = SimpleNamespace(name='update_contact_notes')
        logs = SimpleNamespace(name='query_logs')
        self.c.contact_notes = object()
        self.c.api.tools = (notes, logs)
        self.c.api.turn_tools = self.c.api.tools
        self.assertEqual(self.controller.refresh(), 'updated')
        self.assertIn('| Registered tools | query_logs, update_contact_notes |', self.path.read_text())

        self.c.api.turn_tools = (logs,)
        self.assertEqual(self.controller.refresh(), 'updated')
        report = self.path.read_text()
        self.assertIn('| Registered tools | query_logs |', report)
        self.assertIn('| Log access | Connected |', report)
        self.assertIn('| Contact notes | Enabled |', report)
        self.assertNotIn('Tool: update_contact_notes', report)
        self.assertEqual(self.controller.refresh(), 'unchanged')

        self.c.api.turn_tools = ()
        self.assertEqual(self.controller.refresh(), 'updated')
        self.assertIn('| Registered tools | None |', self.path.read_text())
        self.assertIn('| Log access | Not connected |', self.path.read_text())
        self.c.api.turn_tools = self.c.api.tools
        self.assertEqual(self.controller.refresh(), 'updated')
        self.assertIn('| Tool: update_contact_notes | Available |', self.path.read_text())
