"""Live reset with synthetic identities and real recorder subprocesses."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from tests.checkout import ROOT
from marionette.chat.commands import recognize
from marionette.chat.conversation import Conversation
from marionette.memory.contact_notes import ContactNotes
from marionette.memory.contacts import ContactProfiles
from marionette.memory.soul import Soul
from marionette.persistence.ram_logs import RamLogs
from marionette.persistence.reset_boundary import BoundaryReader, marker
from marionette.persistence.storage import Store
from marionette.skills.library import SkillLibrary
from marionette.tools.binding import scratchpads_for


class MemoryResetTests(unittest.TestCase):
    def test_marker_survives_every_chunk_boundary(self):
        token='00000000-0000-0000-0000-000000000001'
        value=b'before'+marker(token)+b'after'
        for cut in range(len(value)+1):
            reader=BoundaryReader()
            result=list(reader.feed(value[:cut]))+list(reader.feed(value[cut:]))
            self.assertEqual([g for g,p in result if g], [token])
            self.assertEqual(b''.join(p for g,p in result),b'beforeafter')

    def test_owner_reset_both_sources_keeps_model_and_cannot_resurrect_logs(self):
        for source, command in (('terminal','/resetmemory'), ('discord','/resetmemory'),
                                ('terminal','/resetall'), ('discord','/resetall')):
            with self.subTest(source=source,command=command), tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                (root/'session').mkdir()
                profiles=ContactProfiles(root/'contacts/profiles.json')
                owner=profiles.profiles[0]
                owner_id = owner['uuid']
                other = profiles.add('Other')
                profiles.data['private_tag'] = 'old registry field'
                owner.update(name='Former name', preferred_name='Former nickname', timezone='UTC',
                             private_details={'note': 'old owner field'}, terminal_enabled=False)
                owner['linked_accounts'] = [
                    {'service': 'discord', 'account_id': '123', 'alias': 'old account field'},
                    {'service': 'future_chat', 'account_id': 'old account'},
                    {'service': 'discord', 'account_id': '456', 'details': {'note': 'old note'}},
                ]
                other['linked_accounts'] = [{'service': 'discord', 'account_id': '789'}]
                profiles.profiles.reverse()  # Ownership follows the UUID, regardless of list order.
                profiles.save()
                notes=ContactNotes(root/'contact_notes')
                identity=profiles.resolve('terminal',owner['uuid'])
                heading = notes.current(identity)
                notes.save(owner['uuid'], heading + 'Private old note', expected=heading)
                soul=Soul(root/'soul/profile.json')
                uid=soul.read()['uuid']
                soul.save('Old private soul',soul.read()['revisions'][-1],name='Before')
                (root/'soul/export.json').write_bytes(soul.path.read_bytes())
                dbpath=root/'conversations/marionette.sqlite3'
                store=Store(dbpath)
                session=store.start()
                (root/'session/log-session.json').write_text(json.dumps({'database':str(dbpath),'session':session}))
                old_writer=Store(dbpath)
                store.message(session,'local:00000000-0000-0000-0000-000000000001','terminal:test',identity,'terminal','test','user','input','OLD_SECRET','received')
                api=Mock(closing=threading.Event(), tools=())
                selected = other if source == 'discord' else owner
                conversation=Conversation(api,8192,profiles,selected,notes,store,session,soul)
                conversation.skills = SkillLibrary(root)
                conversation.skills.save('create', 'example', source='test', description='Demo', content='One')
                conversation.skills.save('edit', 'example', source='test', revision=1, content='Two')
                old_pads = scratchpads_for(conversation, other['uuid'])
                personal = scratchpads_for(conversation, uid, scope='personal')
                for pads in (old_pads, personal, scratchpads_for(conversation, owner['uuid'])):
                    pads.update('focus', 'OLD_SECRET', message_id='local:00000000-0000-0000-0000-000000000001')
                self.assertEqual(store.db.execute('SELECT count(*) FROM scratchpads').fetchone()[0], 3)
                conversation.histories={'terminal:test':[{'role':'user','content':'OLD_SECRET'}], 'discord:123':[{'role':'user','content':'old'}]}
                capture=ROOT/'src/marionette/storage.py'
                processes=[]
                try:
                    for stream in ('diagnostic','terminal'):
                        processes.append(subprocess.Popen([sys.executable,str(capture),str(dbpath),'capture',session,stream],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE))
                    diag,terminal=processes
                    diag.stdin.write(b'0.1 E runtime: OLD_SECRET\n');diag.stdin.flush()
                    terminal.stdin.write(b'OLD_SECRET\n');terminal.stdin.flush()
                    # Ensure recorders have opened the old epoch before requesting reset.
                    deadline=time.monotonic()+5
                    while not store.db.execute('SELECT count(*) FROM events').fetchone()[0]:
                        if time.monotonic()>deadline: self.fail('Recorder did not start')
                        time.sleep(.02)
                    with patch('marionette.logs.diagnostics.log'),patch('marionette.logs.diagnostics.write',side_effect=lambda raw:(diag.stdin.write(raw),diag.stdin.flush())),patch('sys.stdout',Mock(buffer=terminal.stdin)):
                        reset_started = datetime.now(timezone.utc)
                        answer,finish=conversation.turn(command,source=source,sender_id='123' if source=='discord' else None)
                    self.assertEqual(finish,'resetmemory')
                    self.assertIn('Memory reset',answer)
                    if command == '/resetall':
                        self.assertFalse((root/'skills').exists())
                    else:
                        self.assertEqual(conversation.skills.read('example', owner=True)['content'], 'Two')
                        self.assertTrue((root/'skills/revisions/example/1.md').exists())
                    if source == 'discord':
                        self.assertIsNone(conversation.terminal_profile)
                        self.assertFalse({'update_soul', 'manage_skill'} & {t.name for t in api.tools})
                        with patch('marionette.logs.diagnostics.log'):
                            self.assertIn('Select a terminal profile', conversation.turn('/shutdown')[0])
                        self.assertFalse(conversation.shutdown_requested)
                    else:
                        self.assertEqual(conversation.terminal_profile, profiles.profiles[0])
                        self.assertIn('manage_skill', {t.name for t in api.tools})
                    api.reply.assert_not_called()
                    self.assertFalse(api.closing.is_set())
                    self.assertEqual(conversation.histories,{})
                    self.assertFalse(any(old_pads.contents.values()))
                    self.assertFalse(any(personal.contents.values()))
                    self.assertEqual(store.db.execute('SELECT count(*) FROM scratchpads').fetchone()[0], 0)
                    with self.assertRaisesRegex(ValueError, 'reset'):
                        personal.update('focus', 'OLD_SECRET', message_id='discord:11')
                    if source == 'terminal':
                        self.assertEqual(set(conversation.scratchpads), {('contact', owner_id), ('personal', uid)})
                        for pads in conversation.scratchpads.values():
                            self.assertFalse(any(pads.contents.values()))
                    else:
                        self.assertEqual(conversation.scratchpads, {})
                    self.assert_reset_owner(profiles, owner_id, reset_started)
                    self.assertEqual(soul.read()['uuid'],uid)
                    self.assertEqual(soul.read()['revisions'][-1]['content'],'')
                    self.assertEqual(len(soul.read()['revisions']),1)
                    self.assertEqual(list(notes.directory.iterdir()),[])
                    self.assertFalse((root/'soul/export.json').exists())
                    self.assertIsNone(old_writer.event(session,'discord',b'OLD_SECRET delayed'))
                    self.assertEqual(store.db.execute('SELECT count(*) FROM messages').fetchone()[0],0)
                    for proc in processes:proc.stdin.close()
                    for proc in processes:
                        self.assertEqual(proc.wait(timeout=5),0,proc.stderr.read().decode())
                    self.assertFalse(any(b'OLD_SECRET' in bytes(r[0]) for r in store.db.execute('SELECT raw FROM events')))
                    self.assertEqual(store.db.execute('SELECT count(*) FROM failures').fetchone()[0],0)
                    self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                finally:
                    for proc in processes:
                        if proc.poll() is None:proc.kill();proc.wait()
                        if not proc.stdin.closed:proc.stdin.close()
                        proc.stderr.close()
                    old_writer.close();store.close()

    def assert_reset_owner(self, profiles, owner_id, reset_started):
        saved = ContactProfiles(profiles.path)
        self.assertEqual(saved.data, profiles.data)
        owner = saved.profiles[0]
        self.assertEqual(saved.data, {
            'schema_version': 2,
            'owner_uuid': owner_id,
            'profiles': [{
                'uuid': owner_id, 'name': 'Phat', 'preferred_name': None, 'timezone': None,
                'created_at': owner['created_at'], 'updated_at': owner['updated_at'],
                'linked_accounts': [
                    {'service': 'discord', 'account_id': '123'},
                    {'service': 'discord', 'account_id': '456'},
                ],
            }],
        })
        for field in ('created_at', 'updated_at'):
            self.assertGreaterEqual(datetime.fromisoformat(owner[field]), reset_started)
        self.assertEqual(saved.terminal_profiles, [owner])
        for account in ('123', '456'):
            self.assertEqual(saved.resolve('discord', account)['contact_uuid'], owner_id)

    def test_nonowner_cannot_reset_or_invoke_model(self):
        with tempfile.TemporaryDirectory() as directory,patch('marionette.logs.diagnostics.log'):
            profiles=ContactProfiles(Path(directory)/'profiles.json')
            api=Mock(closing=threading.Event())
            convo=Conversation(api,8192,profiles,profiles.profiles[0])
            convo.histories={'saved':[{'role':'user','content':'preserve'}]}
            with patch('marionette.memory.memory_reset.reset_memory') as reset:
                for command in ('/resetmemory', '/resetskills', '/resetall'):
                    answer,finish=convo.turn(command,source='discord',sender_id='999')
                    self.assertEqual(answer, 'Access Denied')
                reset.assert_not_called();api.reply.assert_not_called()
                self.assertTrue(convo.histories['saved'])
            self.assertEqual(recognize('/resetmemory','discord'),'resetmemory')
            self.assertEqual(recognize('/resetmemory','terminal'),'resetmemory')

    def test_interrupted_boundary_never_saves_old_ram(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'db.sqlite3');session=store.start()
            ram=RamLogs(store,session)
            ram.append(b'0.1 E runtime: OLD_SECRET\n','both')
            store.reset_memory(session,'00000000-0000-0000-0000-000000000001')
            ram.save()
            self.assertEqual(store.db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            self.assertEqual(store.db.execute('SELECT count(*) FROM failures').fetchone()[0],0)
            ram.close();store.close()

    def test_stale_queued_dm_is_discarded_without_reading_model(self):
        import io
        from marionette.interfaces import terminal
        api = Mock(closing=threading.Event())
        convo = Conversation(api, 8192)
        convo.epoch = 'old'
        put = convo.incoming.put

        def cross_reset_boundary(queued):
            put(queued)
            convo.epoch = 'new'
            self.assertTrue(terminal.display_discord(convo))

        with patch.object(convo.incoming, 'put', side_effect=cross_reset_boundary), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            result = convo.submit_discord('OLD_SECRET', sender_id='123', generation='old')
        self.assertIn('discarded', result[0])
        self.assertNotIn('OLD_SECRET', output.getvalue())
        api.reply.assert_not_called()
        self.assertFalse(convo.histories)
        self.assertIn('discarded',convo.submit_discord('OLD_SECRET',sender_id='123',generation='old')[0])

    def test_owner_claim_cannot_override_resolved_account(self):
        from marionette.chat.permissions import require_owner
        with tempfile.TemporaryDirectory() as directory:
            profiles=ContactProfiles(Path(directory)/'profiles.json')
            owner=profiles.profiles[0]
            profiles.register_discord('999')
            with self.assertRaises(PermissionError):
                require_owner({'contact_uuid':owner['uuid'],'source':'discord','sender_id':'999'},profiles)
