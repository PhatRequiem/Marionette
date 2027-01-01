"""Check the project's inline Markdown links offline, including heading fragments."""
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]


def broken_links(root, documents):
    headings = {}
    links = []
    for source in documents:
        headings[source] = set()
        fenced = False
        for number, line in enumerate(source.read_text(encoding='utf-8').splitlines(), 1):
            if line.lstrip().startswith(('```', '~~~')):
                fenced = not fenced
                continue
            if fenced:
                continue
            heading = re.match(r'^#{1,6}\s+(.+)', line)
            if heading:
                slug = re.sub(r'[^\w -]', '', heading[1].strip().lower()).replace(' ', '-')
                headings[source].add(slug)
            prose = re.sub(r'`[^`]*`', '', line)
            for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', prose):
                links.append((source, number, link))

    errors = []
    for source, number, link in links:
        url = urlsplit(link)
        if url.scheme or url.netloc:
            continue
        target = (source.parent / unquote(url.path)).resolve() if url.path else source
        location = f'{source.relative_to(root)}:{number}'
        if not target.is_relative_to(root) or not target.exists():
            errors.append(f'{location} missing path {link}')
        elif target.suffix == '.md' and url.fragment:
            if unquote(url.fragment) not in headings.get(target, ()):
                errors.append(f'{location} missing heading {link}')
    return errors


class DocumentationTests(unittest.TestCase):
    def test_project_links(self):
        documents = [ROOT / name for name in ('README.md', 'STARTUP.md', 'AGENTS.md')]
        for folder in ('docs', 'prompts', 'skills/foundational'):
            for path in sorted((ROOT / folder).rglob('*.md')):
                if any(part.startswith('.') for part in path.relative_to(ROOT).parts):
                    continue
                if path.resolve() == path:
                    documents.append(path)
        errors = broken_links(ROOT, documents)
        self.assertFalse(errors, '\n'.join(errors))

    def test_reports_missing_paths_and_headings_with_source_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            guide = root / 'Guide.md'
            guide.write_text('# Setup: Linux\n[Here](#setup-linux)\n', encoding='utf-8')
            page = root / 'README.md'
            page.write_text(
                '[Guide](Guide.md#setup-linux) [External](https://example.org/) `[Link](path)`\n'
                '[Missing](missing.md) [Old](Guide.md#old)\n'
                '```md\n[Example](example.md)\n```\n',
                encoding='utf-8',
            )
            self.assertEqual(broken_links(root, [page, guide]), [
                'README.md:2 missing path missing.md',
                'README.md:2 missing heading Guide.md#old',
            ])


if __name__ == '__main__':
    unittest.main()
