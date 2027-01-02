"""Isolated synthetic checks; no real models, conversations, or desktop windows."""
from contextlib import closing
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

from tests.checkout import ROOT
from marionette.persistence.storage import Store, open_read
from tests.fixtures.launcher import LauncherFixture

spec = importlib.util.spec_from_file_location('setup', ROOT / 'scripts/native-linux/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='marionette-setup-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_checksum_failure_preserves_existing_file_and_cleans_partial(self):
        target = self.root / 'model'
        target.write_bytes(b'original')
        config = {'url': 'https://invalid.test/model', 'sha256': '0' * 64}
        with patch.object(setup.urllib.request, 'urlopen', return_value=io.BytesIO(b'bad')):
            with self.assertRaisesRegex(RuntimeError, 'Checksum mismatch'):
                setup.download(config, target)
        self.assertEqual(target.read_bytes(), b'original')
        self.assertEqual(list(self.root.glob('*.part')), [])

    def test_verified_download_and_cached_rerun(self):
        target = self.root / 'model'
        config = {'url': 'https://invalid.test/model', 'sha256': hashlib.sha256(b'valid').hexdigest()}
        with patch.object(setup.urllib.request, 'urlopen', return_value=io.BytesIO(b'valid')) as fetch:
            setup.download(config, target)
            setup.download(config, target)
            self.assertEqual(fetch.call_count, 1)
        self.assertEqual(target.read_bytes(), b'valid')

    def test_shared_catalog_preserves_unrelated_entries_and_conflicts(self):
        spec = dict(setup.MANIFEST['model'], sha256=hashlib.sha256(b'valid').hexdigest())
        path = self.root / spec['directory'] / spec['filename']
        catalog = self.root / 'catalog.json'
        catalog.write_text(json.dumps({'models': [{'path':'other'}], 'extra':True}))
        with patch.object(setup.urllib.request, 'urlopen', return_value=io.BytesIO(b'valid')) as fetch:
            setup.install_model(spec, self.root)
            first = catalog.stat().st_ino
            setup.install_model(spec, self.root)
            self.assertEqual(first, catalog.stat().st_ino)
            self.assertEqual(fetch.call_count, 1)
            data = json.loads(catalog.read_text())
            self.assertTrue(data['extra'])
            other, entry = data['models']
            self.assertEqual(other, {'path':'other'})
            self.assertEqual(entry['sha256'], spec['sha256'])
            self.assertEqual(entry['bytes'], 5)
            self.assertEqual(entry['download_url'], spec['url'])
            self.assertEqual(entry['publisher'], spec['repository'].split('/')[0])
            with self.assertRaisesRegex(RuntimeError, 'Conflicting'):
                setup.install_model(dict(spec, revision='different'), self.root)
            path.write_bytes(b'preserve')
            with self.assertRaisesRegex(RuntimeError, 'checksum differs'):
                setup.install_model(spec, self.root)
            self.assertEqual(path.read_bytes(), b'preserve')
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(json.loads(catalog.read_text()), data)

    def test_launcher_does_not_inherit_private_session_overrides(self):
        overrides = {f'MARIONETTE_{key}': str(self.root/'unrelated') for key in
                     ('DATA_DIR', 'LOG_DB', 'SESSION_SOCKET', 'SETUP_DATASHEET_PATH', 'LOG_SESSION')}
        with patch.dict(os.environ, overrides):
            fixture = LauncherFixture(self)
            self.assertFalse(overrides.keys() & fixture.env.keys())

    def test_python_requirement_before_download(self):
        with patch.object(setup.sys, 'version_info', (3, 11)), patch.object(setup, 'install') as install:
            with self.assertRaisesRegex(SystemExit, '3.12'):
                setup.main()
            install.assert_not_called()

    def test_storage_and_queries_follow_alternate_paths(self):
        from marionette.logs import query as log_query
        data = self.root / 'alternate data'
        sheet = self.root / 'sheet'
        scripts = self.root / 'scripts/native-linux'
        scripts.mkdir(parents=True)
        shutil.copy2(ROOT / 'scripts/native-linux/storage.sh', scripts)
        (self.root / 'src').symlink_to(ROOT / 'src', target_is_directory=True)
        for override in ('', str(self.root / 'alternate logs')):
            env = dict(MARIONETTE_DATA_DIR=str(data), MARIONETTE_LOG_DIR=override,
                       MARIONETTE_SETUP_DATASHEET_PATH=str(sheet), PATH=os.environ['PATH'])
            db = Path(override or data/'conversations') / 'marionette.sqlite3'
            subprocess.run([scripts / 'storage.sh', 'init'], env=env, check=True)
            self.assertTrue(db.is_file())
            with patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', ['log-query']), \
                    patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'{}'))), \
                    patch.object(log_query, 'handle', return_value={}) as handle, patch('builtins.print'):
                self.assertEqual(log_query.main(), 0)
                self.assertEqual(handle.call_args.kwargs['database'], db)
                self.assertEqual(handle.call_args.kwargs['datasheet'], sheet)
                self.assertEqual(handle.call_args.kwargs['socket_path'], data/'session/chat.sock')

    def test_runtime_install_repeat_and_corruption_detection(self):
        archive = self.root / 'runtime.tar.gz'
        with tarfile.open(archive, 'w:gz') as bundle:
            member = tarfile.TarInfo('bin/completion')
            member.mode = 0o755
            member.size = len(b'fake runtime')
            bundle.addfile(member, io.BytesIO(b'fake runtime'))
        destination = self.root / 'installed'
        setup.install_runtime(archive, destination, 'bin/completion')
        executable = destination / 'bin/completion'
        inode = executable.stat().st_ino
        setup.install_runtime(archive, destination, 'bin/completion')
        self.assertEqual(executable.stat().st_ino, inode)
        executable.write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError, 'Runtime differs'):
            setup.install_runtime(archive, destination, 'bin/completion')
        self.assertEqual(executable.read_bytes(), b'changed')

    def test_offline_setup_rerun_and_launcher_share_install_paths(self):
        for custom in (False, True):
            with self.subTest(custom_libraries=custom):
                fixture = LauncherFixture(self)
                scripts = fixture.launcher.parent
                shutil.copy2(ROOT / 'scripts/native-linux/setup.py', scripts)
                agent_stub = scripts / 'setup-agent.sh'
                agent_stub.write_text('#!/bin/sh\nexit 0\n')
                agent_stub.chmod(0o755)
                (fixture.root / 'tools/uv').symlink_to(agent_stub)
                shared = fixture.home / 'AI Infrastructure'
                apps, models = shared / 'AI Apps', shared / 'AI Local Models'
                if custom:
                    apps, models = self.root / 'other apps', self.root / 'other models'
                    fixture.env.update(MARIONETTE_APPS_DIR=str(apps), MARIONETTE_MODELS_DIR=str(models))

                archive = self.root / 'engine.tar.gz'
                fixture.runtime.write_text('#!/bin/sh\n[ "$1" = --version ] && echo "$0"\n')
                with tarfile.open(archive, 'w:gz') as bundle:
                    bundle.add(fixture.runtime, arcname='bin/engine')
                model = fixture.model.rename(self.root / 'tiny.gguf')
                manifest = {
                    'runtime': dict(directory='engines', version='v1', executable='bin/engine',
                                    url=archive.as_uri(), sha256=setup.digest(archive)),
                    'model': dict(directory='sample', filename='tiny.gguf', provider='Synthetic',
                                  family='Test', size='tiny', variant='Base', precision='test',
                                  upstream='synthetic', revision='v1', repository='test/sample',
                                  url=model.as_uri(), sha256=setup.digest(model)),
                }
                (scripts / 'downloads.json').write_text(json.dumps(manifest))

                def install():
                    result = subprocess.run([sys.executable, scripts / 'setup.py'], cwd='/tmp',
                                            env=fixture.env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('Setup complete', result.stdout)

                install()
                # The rerun must work with just the verified cache and installed model.
                archive.unlink()
                model.unlink()
                install()
                self.assertEqual((models / 'sample/tiny.gguf').read_bytes(), b'synthetic')
                result = fixture.run_chat('--version')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), str(apps / 'engines/v1/bin/engine'))

    def test_setup_uses_shared_model_and_app_libraries(self):
        home = self.root / 'synthetic home'
        for override in ['', str(self.root / 'custom model library')]:
            with self.subTest(override=override), patch.dict(os.environ, MARIONETTE_MODELS_DIR=override, MARIONETTE_APPS_DIR=override), \
                    patch.object(Path, 'home', return_value=home), patch.object(setup, 'ROOT', self.root), \
                    patch.object(setup.subprocess, 'run'), patch.object(setup, 'download') as download, patch.object(setup, 'install_runtime') as install_runtime:
                model = setup.MANIFEST['model']
                expected_root = Path(override) if override else home / 'AI Infrastructure' / 'AI Local Models'
                target = expected_root / model['directory'] / model['filename']
                target.parent.mkdir(parents=True)
                target.write_bytes(b'test')
                setup.install()
                self.assertEqual(download.call_args.args, (model, expected_root / model['directory'] / model['filename']))
                self.assertFalse((self.root / 'data/models').exists())
                runtime = setup.MANIFEST['runtime']
                expected_apps = Path(override) if override else home / 'AI Infrastructure' / 'AI Apps'
                archive = self.root / 'data/downloads' / runtime['url'].rsplit('/', 1)[-1]
                self.assertEqual(install_runtime.call_args.args, (archive, expected_apps / runtime['directory'] / runtime['version'], runtime['executable']))
                self.assertFalse((self.root / 'runtime/llama.cpp').exists())


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.fixture = LauncherFixture(self)

    def test_chat_and_query_share_private_report_without_touching_docs(self):
        data = self.fixture.root / 'separate data'
        self.fixture.env['MARIONETTE_DATA_DIR'] = str(data)
        guide = self.fixture.root / 'docs/setup-datasheet.md'
        before = guide.read_bytes()
        command = [ROOT / 'scripts/native-linux/log-query.sh']

        def query(*args):
            return subprocess.run([*command, *args], cwd='/tmp', env=self.fixture.env,
                                  input='{"lookup":"setup","target":"startup"}',
                                  capture_output=True, text=True)

        self.assertEqual(json.loads(query().stdout)['status'], 'unavailable')
        self.assertNotEqual(query('--datasheet', str(data / 'missing.md')).returncode, 0)
        self.assertFalse(data.exists())
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(query().stdout)['data']['startup_status'], 'ready')
        self.assertTrue((data / 'setup-datasheet.md').is_file())
        self.assertFalse((self.fixture.root / 'data/setup-datasheet.md').exists())
        self.assertEqual(guide.read_bytes(), before)

    def test_application_startup_failures_never_report_ready(self):
        sheet = self.fixture.root / 'data/setup-datasheet.md'
        for component in ('profiles', 'soul', 'connection'):
            with self.subTest(component=component):
                if component == 'profiles':
                    broken = self.fixture.root/'data/contacts/profiles.json'
                elif component == 'soul':
                    broken = self.fixture.root/'data/soul/profile.json'
                else:
                    broken = self.fixture.root/'data/session/chat.sock'
                broken.parent.mkdir(parents=True,exist_ok=True)
                if component == 'connection':
                    broken.mkdir()
                else:
                    broken.write_text('{}')
                try:
                    result = self.fixture.run_chat()
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('Startup status: **failed**',sheet.read_text())
                    self.assertNotIn('Ready. Context limit:',result.stdout)
                finally:
                    if broken.is_dir(): broken.rmdir()
                    else: broken.unlink()

    def reset_chat(self, next_message):
        # Input already waiting when reset runs must be discarded. Supply fresh
        # text only after the application acknowledges the new generation.
        output = self.fixture.root / 'reset-output'
        with output.open('w') as stream:
            proc = subprocess.Popen(['bash', str(self.fixture.launcher)], stdin=subprocess.PIPE,
                stdout=stream, stderr=subprocess.STDOUT, env=self.fixture.env, text=True,
                cwd='/tmp', start_new_session=True)
            try:
                proc.stdin.write('1\nOLD_RESET_SENTINEL\n/resetmemory\nSTALE_QUEUED_LINE\n')
                proc.stdin.flush()
                deadline = time.monotonic() + 20
                while 'Memory reset. Soul, contact notes' not in output.read_text():
                    self.assertIsNone(proc.poll(), output.read_text())
                    self.assertLess(time.monotonic(), deadline, output.read_text())
                    time.sleep(.02)
                proc.communicate(next_message + '\n/exit\n', timeout=15)
                self.assertEqual(proc.returncode, 0, output.read_text())
                return output.read_text()
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.communicate(timeout=10)

    def test_alternate_data_directory_reset(self):
        data = self.fixture.root/'alternate data'
        self.fixture.env['MARIONETTE_DATA_DIR'] = str(data)
        self.fixture.env.pop('MARIONETTE_LOG_DIR', None)
        self.reset_chat('new sentinel')
        self.assertTrue((data/'contacts/profiles.json').exists())
        self.assertFalse((self.fixture.root/'data/contacts').exists())
        self.assertFalse((data/'session/log-session.json').exists())
        with closing(open_read(data/'conversations/marionette.sqlite3')) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT content FROM messages WHERE kind='input'")],['new sentinel'])

    def test_reasoning_separate_from_chat_and_saved(self):
        self.fixture.runtime.write_text(self.fixture.runtime.read_text().replace(
            "{'content': 'Synthetic reply.'}",
            "{'reasoning_content': 'SEPARATE_THOUGHT', 'content': 'Synthetic reply.'}"))
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotIn('SEPARATE_THOUGHT',result.stdout)
        self.assertIn('SEPARATE_THOUGHT',self.fixture.saved('reasoning'))
        self.assertIn('Marionette — Reasoning',(self.fixture.root/'viewer-calls.txt').read_text())
        self.assertIn('Synthetic reply.',result.stdout)
        with closing(open_read(self.fixture.logs/'marionette.sqlite3')) as db:
            self.assertEqual(db.execute("SELECT content FROM messages WHERE kind='reasoning'").fetchone()[0],'SEPARATE_THOUGHT')

    def test_owner_shutdown_uses_orderly_launcher_cleanup(self):
        result = subprocess.run(['bash', str(self.fixture.launcher)],
            input='1\nhello before shutdown\n/shutdown\n', text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.fixture.env, cwd='/tmp', timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Shutting down Marionette', result.stdout)
        with closing(open_read(self.fixture.logs / 'marionette.sqlite3')) as db:
            self.assertIsNotNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])
            self.assertIn('hello before shutdown', [r[0] for r in db.execute("SELECT content FROM messages WHERE kind='input'")])
            self.assertGreater(db.execute("SELECT count(*) FROM events WHERE stream='diagnostic'").fetchone()[0], 0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_live_reset_through_launcher_keeps_server_and_clears_previous_turn(self):
        self.fixture.logs = self.fixture.root / 'data/conversations'
        self.fixture.env['MARIONETTE_LOG_DIR'] = str(self.fixture.logs)
        output = self.reset_chat('new turn')
        self.assertNotIn('MARIONETTE_RESET:', output)
        with closing(open_read(self.fixture.logs / 'marionette.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0],1)
            self.assertEqual([r[0] for r in db.execute("SELECT content FROM messages WHERE kind='input'")], ['new turn'])
            self.assertFalse(any(b'OLD_RESET_SENTINEL' in bytes(r[0]) for r in db.execute('SELECT raw FROM events')))
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_private_pairs_separation_quoting_and_viewer_failure(self):
        marker = self.fixture.root / 'must-not-exist'
        payload = 'literal $(touch ' + str(marker) + ') ; "quoted"'
        for _ in range(2):
            result = self.fixture.run_chat('--synthetic-argument', payload)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(marker.exists())
        calls = (self.fixture.root / 'viewer-calls.txt').read_text()
        self.assertEqual(calls.count('Connections and requests'), 2)
        self.assertEqual(calls.count('Model processing'), 2)
        database = self.fixture.logs / 'marionette.sqlite3'
        with closing(open_read(database)) as db:
            sessions = db.execute('SELECT * FROM sessions').fetchall()
            self.assertEqual(len(sessions), 2)
            self.assertTrue(all(row['ended_at'] for row in sessions))
            self.assertEqual(db.execute('SELECT count(*) FROM messages WHERE kind="answer"').fetchone()[0], 2)
        for session in sessions:
            chat = self.fixture.saved('terminal', session['id'])
            debug = self.fixture.saved('model', session['id'])
            self.assertIn('Synthetic reply.', chat)
            self.assertIn(payload, debug)
            self.assertIn(str(self.fixture.model), debug)
            self.assertIn('--cache-ram 5120', debug)
            self.assertIn('--parallel 1', debug)
            self.assertNotIn('synthetic diagnostic', chat)
            self.assertIn('synthetic diagnostic', debug)
            self.assertIn('Local server stopped. Shutdown requested (status 0).', debug)
            self.assertIn('Exit status: 0', debug)
            self.assertIn('Debug window could not open', result.stderr)
            self.assertIn('synthetic diagnostic', self.fixture.saved('server', session['id']))
        self.assertFalse(list(self.fixture.logs.glob('*.txt')))
        self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)

    def test_second_chat_is_rejected_before_creating_logs(self):
        with (self.fixture.root / 'data/.chat.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 1)
        self.assertIn('already running', result.stderr)
        self.assertFalse(self.fixture.logs.exists())

    def test_child_failure_is_recorded_and_returned(self):
        result = self.fixture.run_chat('--test-fail')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Chat exited with status 1', result.stderr)
        self.assertIn('status 7', self.fixture.saved('model'))

    def test_server_exit_after_readiness_is_still_a_failure_on_exit_command(self):
        server = self.fixture.runtime.read_text()
        endpoint = "elif self.path == '/v1/chat/completions':"
        for code in (17, 0):
            with self.subTest(code=code):
                self.fixture.runtime.write_text(server.replace(endpoint, f'{endpoint}\n            sys.exit({code})'))
                result = self.fixture.run_chat()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('Ready. Context limit:', result.stdout)
                detail = f'Local server exited unexpectedly after readiness (status {code}).'
                self.assertIn(detail, result.stdout)
                saved = self.fixture.saved('model')
                self.assertIn(f'Client error: {detail}', saved)
                self.assertIn('Exit status: 1', saved)
                with closing(open_read(self.fixture.logs/'marionette.sqlite3')) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM sessions WHERE ended_at IS NULL').fetchone()[0], 0)

    def test_failed_shutdown_save_leaves_session_unfinished_and_conversation_durable(self):
        database = self.fixture.logs/'marionette.sqlite3'
        with closing(Store(database)) as store:
            store.db.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON events WHEN NEW.stream='diagnostic'
                                BEGIN SELECT RAISE(ABORT, 'synthetic save failure'); END""")
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Diagnostic log writer failed', result.stderr)
        self.assertFalse((self.fixture.root/'data/session/log-session.json').exists())
        with closing(open_read(database)) as db:
            self.assertIsNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE stream='diagnostic'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT content FROM messages WHERE kind='answer'").fetchone()[0], 'Synthetic reply.')

    def test_failed_terminal_writer_leaves_session_unfinished(self):
        database = self.fixture.logs/'marionette.sqlite3'
        with closing(Store(database)) as store:
            store.db.execute("""CREATE TRIGGER fail_terminal BEFORE INSERT ON events WHEN NEW.stream='terminal'
                                BEGIN SELECT RAISE(ABORT, 'synthetic terminal failure'); END""")
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Terminal log writer failed', result.stderr)
        with closing(open_read(database)) as db:
            self.assertIsNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])

    def test_inspection_skips_missing_prompts_and_does_not_create_a_session(self):
        (self.fixture.root / 'prompts').rename(self.fixture.root / 'unavailable prompts')
        result = self.fixture.run_chat('--version')
        self.assertEqual(result.returncode, 0)
        self.assertIn('synthetic runtime', result.stdout)
        self.assertFalse(self.fixture.logs.exists())
        self.assertFalse((self.fixture.root / 'data/session').exists())

    def test_custom_shared_library_with_spaces(self):
        library = self.fixture.root / 'custom model library'
        target = library / 'Language/test/test.gguf'
        target.parent.mkdir(parents=True)
        self.fixture.model.rename(target)
        self.fixture.env['MARIONETTE_MODELS_DIR'] = str(library)
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(target), self.fixture.saved('model'))
        self.assertFalse((self.fixture.root / 'data/models').exists())

    def test_custom_shared_runtime_with_spaces(self):
        apps = self.fixture.root / 'custom app library'
        target = apps / 'Inference Engines/Language Models/llama.cpp/test/bin/completion'
        target.parent.mkdir(parents=True)
        self.fixture.runtime.rename(target)
        self.fixture.env['MARIONETTE_APPS_DIR'] = str(apps)
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Synthetic reply.', self.fixture.saved('terminal'))
        self.assertFalse((self.fixture.root / 'runtime/llama.cpp').exists())

    def test_ctrl_c_drains_recorders_and_stops_server(self):
        output = self.fixture.root / 'interrupt.txt'
        with output.open('w') as stream:
            process = subprocess.Popen(['bash', str(self.fixture.launcher)], stdin=subprocess.PIPE,
                stdout=stream, stderr=subprocess.STDOUT, env=self.fixture.env, text=True, start_new_session=True)
            try:
                process.stdin.write('1\n'); process.stdin.flush()
                deadline = time.monotonic() + 10
                while 'Ready.' not in output.read_text():
                    self.assertIsNone(process.poll(), output.read_text())
                    self.assertLess(time.monotonic(), deadline, output.read_text())
                    time.sleep(.02)
                os.killpg(process.pid, signal.SIGINT)
                process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, output.read_text())
                self.assertIn('Local server stopped.', self.fixture.saved('model'))
                self.assertIn('Exit status: 0', self.fixture.saved('model'))
                self.assertFalse((self.fixture.root / 'data/session/chat.sock').exists())
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.communicate(timeout=10)

    def assert_startup_rejected(self, reason, filename):
        result = self.fixture.run_chat()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(reason, result.stderr)
        self.assertIn(filename, result.stderr)
        self.assertFalse(self.fixture.logs.exists())
        self.assertFalse((self.fixture.root / 'data/session').exists())

    def test_missing_source_fails_before_creating_logs(self):
        for filename in ('session.py', 'model/task_progress.py', 'chat/turn_clock.py', 'logs/diagnostics.py',
                         'browser/driver.py', 'persistence/storage.py', 'interfaces/terminal.py'):
            with self.subTest(filename=filename):
                source = self.fixture.root / 'src/marionette' / filename
                removed = source.rename(self.fixture.root / source.name)
                try:
                    self.assert_startup_rejected('Application source missing', filename)
                finally:
                    removed.rename(source)

    def test_missing_lazy_import_is_discovered_before_creating_logs(self):
        # A new local dependency must be checked even when its function never runs.
        with (self.fixture.root / 'src/marionette/session.py').open('a') as session:
            session.write('\n\ndef later():\n    from marionette.synthetic_dependency import run\n')
        self.assert_startup_rejected('Application source missing', 'synthetic_dependency.py')

    def test_preflight_checks_nested_modules_and_package_initializers(self):
        source = self.fixture.root / 'src/marionette'
        package = source / 'synthetic'
        package.mkdir()
        with (source / 'session.py').open('a') as session:
            session.write('\n\ndef later():\n    from marionette.synthetic import worker\n')
        self.assert_startup_rejected('Application source missing', 'synthetic/worker.py')
        (package / 'worker.py').write_text('raise AssertionError("preflight must not run this")\n')
        self.assert_startup_rejected('Application source missing', 'synthetic/__init__.py')

    def test_missing_protocols_prompt_fails_before_creating_logs(self):
        (self.fixture.root / 'prompts/protocols.md').unlink()
        self.assert_startup_rejected('Missing application prompt', 'protocols.md')

    def test_optional_tool_still_requires_a_readable_foundational_skill(self):
        skill = self.fixture.root / 'skills/foundational/chromium-browser/SKILL.md'
        skill.write_text('Malformed original')
        self.assert_startup_rejected('Invalid foundational skill', 'chromium-browser/SKILL.md')
        skill.unlink()
        self.assert_startup_rejected('Invalid foundational skill', 'chromium-browser/SKILL.md')

    def test_blank_prompt_fails_before_creating_logs(self):
        (self.fixture.root / 'prompts/identity.md').write_text(' \t\n')
        self.assert_startup_rejected('Missing application prompt', 'identity.md')

    def test_external_server_override_rejected_before_launch(self):
        result = self.fixture.run_chat('--server-base', 'http://example.invalid')
        self.assertEqual(result.returncode, 1)
        self.assertIn('unsupported override', result.stderr)
        self.assertFalse(self.fixture.logs.exists())


if __name__ == '__main__':
    unittest.main()
