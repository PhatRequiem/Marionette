"""Validate the chat checkout without loading agent, Discord or browser dependencies."""
import ast

from marionette.paths import PACKAGE, PROMPTS, ROOT, Prompt


def local_imports(source):
    """Include lazy imports, even inside functions that only run on certain turns."""
    tree = ast.parse(source.read_bytes(), filename=str(source))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == 'marionette':
                yield from (alias.name for alias in node.names)
            elif node.module and node.module.startswith('marionette.'):
                yield node.module.removeprefix('marionette.')
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith('marionette.'):
                    yield alias.name.removeprefix('marionette.')


def check_chat():
    # These run as separate files. Discover the rest from their imports.
    pending = ['__init__', '_checkout', 'browser_driver', 'log_view', 'storage', 'session']
    checked = set()
    while pending:
        module = pending.pop()
        if module in checked:
            continue
        checked.add(module)
        source = PACKAGE.joinpath(*module.split('.')).with_suffix('.py')
        if not source.is_file():
            raise SystemExit(f'Application source missing: {source.relative_to(ROOT)}. Restore the complete checkout.')
        pending.extend(local_imports(source))

    for name in Prompt:
        path = PROMPTS / name
        if not path.is_file() or not path.read_text(encoding='utf-8').strip():
            raise SystemExit(f'Missing application prompt: {name}')


if __name__ == '__main__':
    try:
        check_chat()
    except (OSError, SyntaxError, UnicodeError) as error:
        raise SystemExit(f'Cannot read application files: {error}')
