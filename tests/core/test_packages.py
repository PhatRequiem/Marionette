"""Keep package imports isolated across the agent, browser and Discord environments."""
import ast
import subprocess
import sys
import unittest

from tests.checkout import ROOT

SRC = ROOT / 'src'
GROUPS = ('chat', 'model', 'tools', 'memory', 'skills', 'browser', 'interfaces', 'persistence', 'logs')
RUNNERS = {'storage', 'log_query', 'log_snapshot', 'log_router', 'log_view', 'browser_driver', 'discord_bot'}


class PackageTests(unittest.TestCase):
    def test_package_initializers_need_only_the_standard_library(self):
        probe = """
from importlib import import_module
import sys

for name in sys.argv[1:]:
    package = import_module(name)
    assert package.__file__ and package.__file__.endswith('__init__.py'), name
loaded = {name for name in sys.modules if name.startswith('marionette.')}
assert loaded == set(sys.argv[1:]), loaded - set(sys.argv[1:])
"""
        packages = [f'marionette.{group}' for group in GROUPS]
        result = subprocess.run([sys.executable, '-E', '-S', '-B', '-c', probe, *packages],
                                cwd=SRC, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_local_imports_use_canonical_modules_including_lazy_imports(self):
        sources = list((SRC / 'marionette').rglob('*.py'))
        modules = {'.'.join(path.relative_to(SRC).with_suffix('').parts) for path in sources}
        packages = {name.removesuffix('.__init__') for name in modules if name.endswith('.__init__')}
        bare = {path.stem for path in sources} | set(GROUPS)
        runners = {f'marionette.{name}' for name in RUNNERS}
        for source in sources:
            for node in ast.walk(ast.parse(source.read_bytes(), filename=str(source))):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                location = f'{source.relative_to(SRC)}:{node.lineno} {ast.unparse(node)}'
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    self.assertEqual(node.level, 0, location)
                    names = ([f'{node.module}.{alias.name}' for alias in node.names]
                             if node.module in packages else [node.module])
                for name in names:
                    if name == '_checkout' and source.parent == SRC / 'marionette':
                        continue  # Direct-file entry points bootstrap the checkout.
                    self.assertNotIn(name.partition('.')[0], bare, location)
                    if name.startswith('marionette.'):
                        self.assertNotIn(name, runners, location)
                        self.assertIn(name, modules | packages, location)
