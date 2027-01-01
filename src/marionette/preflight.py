"""Validate the chat checkout without loading agent, Discord or browser dependencies."""
import ast

from marionette.paths import FOUNDATIONS, PACKAGE, PROMPTS, ROOT, Prompt


def local_imports(source):
    """Include lazy imports, even inside functions that only run on certain turns."""
    tree = ast.parse(source.read_bytes(), filename=str(source))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            package, _, name = node.module.partition('.')
            if package != 'marionette':
                continue
            # Package initializers expose no symbols. Imports from a package
            # name its children, while imports from a leaf name its attributes.
            if PACKAGE.joinpath(*name.split('.')).is_dir():
                for alias in node.names:
                    yield f'{name}.{alias.name}' if name else alias.name
            else:
                yield name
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
        parent, _, _ = module.rpartition('.')
        if parent:
            pending.append(parent)
        path = PACKAGE.joinpath(*module.split('.'))
        source = path / '__init__.py' if path.is_dir() else path.with_suffix('.py')
        if not source.is_file():
            raise SystemExit(f'Application source missing: {source.relative_to(ROOT)}. Restore the complete checkout.')
        pending.extend(local_imports(source))

    for name in Prompt:
        path = PROMPTS / name
        if not path.is_file() or not path.read_text(encoding='utf-8').strip():
            raise SystemExit(f'Missing application prompt: {name}')

    # Check originals even for optional tools, before opening a session or logs.
    from marionette.skills.library import parse, safe_path, validate_name
    from marionette.tools.registry import REGISTRY
    for name in sorted({spec.skill for spec in REGISTRY.values()}):
        try:
            path = safe_path(FOUNDATIONS, validate_name(name), 'SKILL.md')
            parse(path, name)
        except (OSError, ValueError) as error:
            raise SystemExit(f'Invalid foundational skill: {name}/SKILL.md. {error}') from None


if __name__ == '__main__':
    try:
        check_chat()
    except (OSError, SyntaxError, UnicodeError) as error:
        raise SystemExit(f'Cannot read application files: {error}')
