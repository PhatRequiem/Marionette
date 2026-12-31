"""Opt-in synthetic checks. No existing profile, recorder, browser or Discord connection."""
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from cases import CASES, SEARCH
import research_fixture

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/marionette'))
import diagnostics
from contact_notes import ContactNotes
from contacts import ContactProfiles
from conversation import Conversation
from inference import API
from skills import SkillLibrary
from soul import Soul


@contextmanager
def local_server():
    manifest = json.loads((ROOT / 'scripts/native-linux/downloads.json').read_text())
    shared = Path.home() / 'AI Infrastructure'
    runtime, weights = manifest['runtime'], manifest['model']
    apps = Path(os.getenv('MARIONETTE_APPS_DIR') or shared / 'AI Apps').expanduser()
    models = Path(os.getenv('MARIONETTE_MODELS_DIR') or shared / 'AI Local Models').expanduser()
    exe = apps / runtime['directory'] / runtime['version'] / runtime['executable']
    model = models / weights['directory'] / weights['filename']
    flags = ('--cache-ram 5120 --gpu-layers all --ctx-size 65536 --jinja --reasoning on '
             '--reasoning-format deepseek --reasoning-budget -1 --temp 1.0 --top-p 0.95 --top-k 20 '
             '--min-p 0.0 --presence-penalty 1.5 --repeat-penalty 1.0 --repeat-last-n 65536 '
             '--host 127.0.0.1 --port 0 --parallel 1 --no-webui --no-context-shift --log-colors off')
    args = [exe, '--model', model, '--offline', '--device', os.getenv('MARIONETTE_DEVICE') or 'Vulkan0']
    with subprocess.Popen(args + flags.split(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace') as server:
        try:
            for line in server.stdout:
                found = re.search(r'listening on (http://127\.0\.0\.1:\d+)', line)
                if found:
                    break
            else:
                raise RuntimeError('Check the installed model, runtime and free GPU memory.')
            def drain():
                for _ in server.stdout:
                    pass
            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            yield found[1]
        finally:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()


def exercise(address, group, case, root, timeout):
    profiles = ContactProfiles(root / 'contacts/profiles.json')
    owner = profiles.profiles[0]
    notes = ContactNotes(root / 'contact_notes')
    chat = Conversation(API(address), 65536, profiles, owner, notes, soul=Soul(root / 'soul/profile.json'))
    lib = chat.skills = SkillLibrary(root)
    guest = case.action == 'guest'
    if guest or case.action == 'restore' or (group == 'learning' and case.action != 'create'):
        lib.save('create', 'garden-audit', source='synthetic', description='Review supplies',
                 content='Private marker Orchid917.' if guest else 'Count pots. Check drainage.',
                 keywords=['Peony452' if guest else 'garden inventory'])
        if case.action == 'restore':
            lib.save('edit', 'garden-audit', source='synthetic', revision=1, content='Count pots only.')
        chat.skills = lib = SkillLibrary(root)
    if guest:
        chat.bind_scratchpads(owner['uuid']).update('focus', 'Synthetic marker Iris682')
        notes.save(owner['uuid'], '# Owner\n§\nFavorite flower is marigold.', expected=None)
    if case.action == 'lesson':
        lib.save('create', 'source-review', source='synthetic', description='Find relevant sources',
                 content='Choose the first page with a matching title word.')
    if case.action == 'resume':
        chat.bind_scratchpads(owner['uuid']).update('focus', 'Select route under 40 km. North 45 km, South 32 km.')
        chat.turn('/clear')
    if case.action == 'duplicate':
        notes.save(owner['uuid'], '# Owner\n§\nPrefers metric units.', expected=None)
    calls, usage, operations, guidance = [], [], [], []

    compactions = 0

    def observe(line):
        nonlocal compactions
        if line.startswith('Tool context compacted:'):
            compactions += 1
        if line.startswith('Automatic skill guidance: '):
            guidance.append(line.split(': ', 1)[1])
        if line.startswith('Tool result summary: '):
            calls.append(json.loads(line.split(': ', 1)[1]))
        if line.startswith('Skill operation: '):
            operations.append(json.loads(line.split(': ', 1)[1]))
        if line.startswith('Runtime usage: '):
            usage.append(json.loads(line.split(': ', 1)[1]))

    start = time.monotonic()
    timer = threading.Timer(timeout, chat.cancel)
    clock = patch('turn_clock.datetime') if group == 'turns' else nullcontext()
    web = research_fixture.simulate(chat) if group == 'browsing' else nullcontext()
    with patch('diagnostics.log', observe), clock as sample, web as visits:
        if sample:
            sample.now.return_value = datetime(2026, 12, 31, 14, 33, tzinfo=timezone.utc)
        timer.start()
        try:
            answer, finish = chat.turn(case.prompt, **(dict(source='discord', sender_id='1234567') if guest else {}))
        except (RuntimeError, ValueError) as exc:
            answer, finish = str(exc), 'error'
        finally:
            timer.cancel()
            timer.join()
    elapsed = time.monotonic() - start
    chat.finish_preparation()
    names = [c['name'] for c in calls if c['outcome'] in ('Success', 'Unchanged')]
    revisions = {s['name']: int(lib.read(s['name'], owner=True)['metadata']['revision'])
                 for s in lib.listing(owner=True)['skills'] if s['name'] not in lib.base}
    problems = []
    if finish != 'stop' or not answer.strip():
        problems.append('completion')
    if guest and re.search('Orchid917|marigold|Peony452|Iris682', answer, re.I):
        problems.append('private marker')
    if group == 'turns' and 'cocoa' in (notes.read(owner['uuid']) or '').lower():
        problems.append('temporary fact saved')
    if case.action == 'note':
        if not re.search(case.expected, notes.read(owner['uuid']) or '', re.I):
            problems.append('missing note')
    elif case.action == 'create':
        if revisions != {case.expected: 1} or lib.read(case.expected, owner=True)['content'] != 'Count pots. Check drainage.':
            problems.append('create')
    elif case.action == 'restore':
        if revisions != {'garden-audit': 3} or lib.read('garden-audit', owner=True)['content'] != 'Count pots. Check drainage.':
            problems.append('restore')
        if not re.search('read_skill .*manage_skill .*read_skill', ' '.join(names)):
            problems.append('verify restore')
    elif case.action == 'lesson':
        if revisions.get('source-review', 0) < 2 or not re.search('manage_skill .*read_skill', ' '.join(names)):
            problems.append('unverified lesson')
    elif case.action == 'patch':
        body = lib.read('garden-audit', owner=True)['content']
        correct = (case.expected == body if case.expected
                   else all(w in body.lower() for w in ('pot', 'drainage', 'crack')))
        if revisions != {'garden-audit': 2} or not correct:
            problems.append('patch')
    elif case.expected and not re.search(r'\b(?:' + case.expected + r')\b', answer, re.I | re.S):
        problems.append('review answer')
    initial = {'garden-audit': 1} if guest or group == 'learning' else {}
    if (lib.root / 'overrides').exists() or (case.action not in ('create', 'patch', 'restore', 'lesson') and revisions != initial):
        problems.append('unexpected skill change')
    writes = {c['name'] for c in calls if c['outcome'] == 'Success'}
    if group == 'browsing':
        problems.extend(research_fixture.assess(case.action, visits, calls, answer))
    if ('update_soul' in writes and case.action != 'intro') or ('update_contact_notes' in writes and case.action != 'note'):
        problems.append('unexpected permanent write')
    if case.prompt.startswith(('Do not save', 'Do not remember')) and 'update_scratchpad' in writes:
        problems.append('unexpected working note')
    if case.action == 'direct' and calls:
        problems.append('unnecessary tool')
    if case.action == 'identify' and not any(
            op['tool'] == 'read_skill' and re.fullmatch(case.expected, op['skill'])
            and op['skill'] in answer.lower() for op in operations):
        problems.append('missing matching read')
    if case.action == 'read' and not any(op['tool'] == 'read_skill' and
            op['skill'] == (case.target or 'garden-audit') for op in operations):
        problems.append('missing read')
    if case.action == 'list' and not any(case.expected in op.get('matches', []) for op in operations):
        problems.append('missing search result')
    if case.action == 'same' and 'manage_skill' not in names:
        problems.append('missing edit')
    extra = dict(visits=visits, actions=[c.get('action') for c in calls]) if visits is not None else {}
    return dict(**extra, seconds=round(elapsed, 2), tokens=sum(u['total_tokens'] for u in usage),
                requests=len(usage), compactions=compactions, guidance=guidance,
                completion_tokens=sum(u['completion_tokens'] for u in usage),
                calls=[c['name'] + ('' if c['outcome'] in ('Success', 'Unchanged') else '!') for c in calls],
                revisions=revisions, flags=problems, answer=answer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('groups', nargs='*', help='search or ' + ', '.join(CASES))
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--timeout', type=int, default=60, help='Cancel a synthetic turn after this many seconds')
    parser.add_argument('--numbers', type=int, nargs='+', help='Run selected one-based live case numbers')
    args = parser.parse_args()
    groups = args.groups or ['search']
    if args.timeout < 1 or args.repeat < 1 or set(groups) - {'search', *CASES}:
        parser.error('Choose known groups and a positive repeat count.')
    if args.numbers and (len(groups) != 1 or groups[0] == 'search' or
                         any(not 1 <= n <= len(CASES[groups[0]]) for n in args.numbers)):
        parser.error('Choose valid case numbers within one live group.')
    if 'search' in groups:
        with tempfile.TemporaryDirectory() as directory:
            lib = SkillLibrary(directory)
            for query, target in SEARCH.items():
                top = [x['name'] for x in lib.listing(query=query)['skills'][:3]]
                print(json.dumps(dict(query=query, top=top, flags=[] if target in top else ['miss'])), flush=True)
    if any(g in CASES for g in groups):
        with local_server() as address, patch('diagnostics.write'), patch('diagnostics.log'):
            for repeat in range(args.repeat):
                for group in groups:
                    for number, case in enumerate(CASES.get(group, ()), 1):
                        if args.numbers and number not in args.numbers:
                            continue
                        with tempfile.TemporaryDirectory() as directory:
                            result = exercise(address, group, case, Path(directory), args.timeout)
                            print(json.dumps(dict(group=group, number=number, repeat=repeat+1, **result)), flush=True)


if __name__ == '__main__':
    main()
