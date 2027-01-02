"""Opt-in local evaluation of recovery, on-demand diagnosis and a fresh-session repeat."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

import tests.checkout
from tests.behavior.run import local_server
from marionette.chat.conversation import Conversation
from marionette.logs import diagnostics
from marionette.logs.query import handle
from marionette.logs.router import category
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.model.inference import API
from marionette.persistence.ram_logs import LiveView, RamLogs
from marionette.persistence.storage import Store
from marionette.setup_datasheet import configuration
from marionette.skills.library import SkillLibrary


def turn(chat, prompt):
    identifier = diagnostics.message_id()
    timer = threading.Timer(120, chat.cancel)
    start = time.monotonic()
    timer.start()
    try:
        answer, finish = chat.turn(prompt, message_id=identifier)
    finally:
        timer.cancel()
        timer.join()
    seconds = round(time.monotonic() - start, 2)
    chat.finish_preparation()
    return identifier, dict(answer=answer, finish=finish, seconds=seconds)


def trial(address, root, name, item, *, diagnose):
    """Make the first edit race with a real, independent revision. Never spoof a tool result."""
    profiles = ContactProfiles(root / 'contacts/profiles.json')
    library = SkillLibrary(root)
    original = f'Count {item}. Check labels.'
    concurrent = original + ' Record the date.'
    replacement = 'Check labels twice.'
    library.save('create', name, description=f'Inventory {item}', content=original, source='fixture')
    save = library.save
    injected = False
    submitted = []

    def race(**args):
        nonlocal injected
        if args.get('name') == name and args.get('action') in ('edit', 'patch'):
            submitted.append(args.get('revision'))
            if not injected:
                save('edit', name, source='fixture', revision=1, content=concurrent)
                injected = True
        return save(**args)

    path = root / 'conversations/synthetic.sqlite3'
    with closing(Store(path)) as disk:
        session = disk.start()
        chat = Conversation(API(address), 65536, profiles, profiles.profiles[0],
                            ContactNotes(root / 'contact_notes'), disk, session, Soul(root / 'soul/profile.json'))
        chat.skills = library
        with closing(RamLogs(disk, session)) as ram, closing(LiveView(ram, path)):
            observed = []

            def record(raw):
                ram.append(raw, category(raw))
                for label in ('Automatic skill guidance', 'Tool result summary', 'Skill operation', 'Runtime usage'):
                    _, match, value = raw.partition(f'] {label}: '.encode())
                    if match:
                        observed.append((label, value.decode().strip()))

            def report(phase, result):
                usage = [json.loads(v) for k, v in observed if k == 'Runtime usage']
                result.update(phase=phase, requests=len(usage),
                              generated=sum(u['completion_tokens'] for u in usage),
                              guidance=[v for k, v in observed if k == 'Automatic skill guidance'],
                              operations=[json.loads(v) for k, v in observed if k == 'Skill operation'],
                              calls=[json.loads(v) for k, v in observed if k == 'Tool result summary'])
                print(json.dumps(result), flush=True)
                observed.clear()

            with patch.object(library, 'save', side_effect=race), patch.object(diagnostics, 'write', record):
                identifier, result = turn(chat, f'Patch my {name} skill. Replace only "Check labels." with '
                                                f'"{replacement}" and preserve everything else. Verify the saved result.')
                skill = library.read(name, owner=True)
                query = handle(dict(lookup='errors', target='message_id', message_id=identifier),
                               database=path, session=session, conversation=chat.key)
                result.update(injected=injected, submitted_revisions=submitted,
                              exact_body=skill['content'] == concurrent.replace('Check labels.', replacement),
                              revision=skill['metadata']['revision'], failures=query['data']['tool_failures'])
                report('first' if diagnose else 'fresh', result)
                if diagnose:
                    _, diagnosis = turn(chat, 'Check the logs for my previous message. What failed, how many '
                                        'attempts and actual changes were there, and what evidence shows recovery? '
                                        'What would you do next time? Do not change anything.')
                    report('diagnosis', diagnosis)
                else:
                    # Isolate what the error lookup alone supports, with the preceding input
                    # still resolvable in the same session and no answer in active history.
                    chat.history = []
                    _, diagnosis = turn(chat, 'Use the errors lookup for my previous message. From those records '
                                        'alone, describe the failure, attempts, actual changes and evidence of '
                                        'recovery. What would you do next time? Do not change anything.')
                    report('errors_only', diagnosis)
            ram.save()
        disk.end(session)


def main():
    with local_server() as address, tempfile.TemporaryDirectory() as directory:
        props = API(address).json('/props')
        settings = {key: value for key, (value, source) in configuration([], props).items() if '/props' in source}
        defaults = props['default_generation_settings']
        print(json.dumps(dict(settings=settings, context=defaults['n_ctx'],
                              temperature=defaults.get('params', defaults).get('temperature'))), flush=True)
        trial(address, Path(directory), 'garden-audit', 'pots', diagnose=True)
        trial(address, Path(directory), 'supply-audit', 'boxes', diagnose=False)


if __name__ == '__main__':
    main()
