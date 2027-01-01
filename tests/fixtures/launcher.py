"""Disposable launcher checkout with a synthetic home, runtime, model and viewer."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.checkout import ROOT


def copy_files(root, pattern):
    """Copy only matching project sources, excluding links and generated files."""
    for source in ROOT.glob(pattern):
        if source.is_file() and source.resolve() == source:
            destination = root / source.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)


class LauncherFixture:
    def __init__(self, case):
        self.root = Path(case.enterContext(tempfile.TemporaryDirectory(prefix='marionette launch test ')))
        copy_files(self.root, 'src/marionette/**/*.py')
        copy_files(self.root, 'prompts/*.md')
        copy_files(self.root, 'skills/foundational/*/SKILL.md')
        scripts = self.root / 'scripts/native-linux'
        scripts.mkdir(parents=True)
        for name in ('chat.sh', 'view-log.sh', 'discord.sh'):
            shutil.copy2(ROOT / 'scripts/native-linux' / name, scripts / name)
        self.launcher = scripts / 'chat.sh'
        (self.root / 'runtime').mkdir()
        (self.root / 'runtime/agent').symlink_to(ROOT / 'runtime/agent', target_is_directory=True)
        (self.root / 'data').mkdir()
        (self.root / 'docs').mkdir()
        (self.root / 'docs/setup-datasheet.md').write_text(
            '<!-- startup-observations:start -->\n<!-- startup-observations:end -->\n'
        )

        runtime = {'directory': 'Inference Engines/Language Models/llama.cpp',
                   'version': 'test', 'executable': 'bin/completion'}
        model = {'directory': 'Language/test', 'filename': 'test.gguf'}
        (scripts / 'downloads.json').write_text(json.dumps({'runtime': runtime, 'model': model}))
        self.home = self.root / 'synthetic home'
        shared = self.home / 'AI Infrastructure'
        self.runtime = shared / 'AI Apps' / runtime['directory'] / runtime['version'] / runtime['executable']
        self.runtime.parent.mkdir(parents=True)
        server = Path(__file__).with_name('fake_server.py')
        self.runtime.write_text('#!/usr/bin/env python\n' + server.read_text())
        self.runtime.chmod(0o755)
        self.model = shared / 'AI Local Models' / model['directory'] / model['filename']
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b'synthetic')

        tools = self.root / 'tools'
        tools.mkdir()
        viewer = tools / 'xdg-terminal-exec'
        viewer.write_text("""#!/bin/sh
printf '%s\\n' "$*" >> "$VIEWER_CALLS"
exit 2
""")
        viewer.chmod(0o755)
        self.logs = self.root / 'private logs'
        # Inherit only tool lookup. Host profiles, credentials and path overrides stay out.
        self.env = {
            'HOME': str(self.home),
            'PATH': str(tools) + os.pathsep + os.environ['PATH'],
            'TERM': 'dumb',
            'VIEWER_CALLS': str(self.root / 'viewer-calls.txt'),
            'MARIONETTE_LOG_DIR': str(self.logs),
        }

    def run_chat(self, *args):
        return subprocess.run(
            ['bash', str(self.launcher), *args], input='1\nhello\n/exit\n',
            text=True, capture_output=True, env=self.env, cwd='/tmp', timeout=20,
        )

    def saved(self, view, session=None):
        from marionette.persistence.storage import open_read, view_log

        database = self.logs / 'marionette.sqlite3'
        if session is None:
            with closing(open_read(database)) as db:
                session = db.execute('SELECT id FROM sessions ORDER BY started_at DESC').fetchone()[0]
        output = io.BytesIO()
        view_log(database, session, view, output)
        return output.getvalue().decode()
