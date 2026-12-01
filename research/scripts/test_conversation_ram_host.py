"""Host lifecycle tests; native ARM module behavior has separate emulator tests."""
import shutil
import hashlib
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

from conversation_ram_host import Bundle, ConversationHost, ROOT
from ram_loader_host import validate_package, ResidentError


class Phone:
    def __init__(self, bundle):
        self.bundle = bundle
        self.current = dict(sid=3, open=1, mode=1, tag=100, error=0)
        self.events = []
        self.last_sequence = 0
        self.last_reply = b''
        self.bad_provider = False
        self.timeout_start = False
        self.close_after_provider = False
        self.closed_once = False
        self.stopping = 0
        self.phase = 6

    def state(self):
        return dict(self.current)

    def upload(self, sid, blob):
        assert self.current['mode'] in (0, 1)
        tag = validate_package(blob)['tag']
        self.events.append(('upload', tag))
        self.current.update(mode=1, tag=tag)
        self.current.update(received=len(blob), total=len(blob))

    def request(self, op, sid, *args):
        assert sid == self.current['sid'] and self.current['open']
        self.events.append(('request', op, self.current['tag']))
        self.last_sequence += 1
        if op == 5:
            self.current['mode'] = 2
            if self.timeout_start and self.current['tag'] == self.bundle.screen.tag:
                raise TimeoutError('Start reply lost')
            return self.current['tag']
        assert op == 8 and args in ((1, *([0] * 32)), (1, 256, *([0] * 31)))
        package = next((p for p in self.bundle.providers if p.tag == self.current['tag']), None)
        if package:
            words = (1, 4 if self.bad_provider else 1, 0x4d000000, package.kind, package.image_bytes)
        else:
            if args[1] == 256:
                self.stopping = 1
            words = (0, self.stopping, self.phase, 0, 123, 0, 3, 1, 2, 2, 5, 3)
        self.last_reply = struct.pack('<' + 'I' * len(words), *words)
        return len(self.last_reply)

    def command(self, op, sid, sequence):
        assert op == 9 and sequence == self.last_sequence
        return '+ERAM:D,' + self.last_reply.hex()

    def stop(self, sid):
        self.events.append(('stop', self.current['tag']))
        self.current['mode'] = 1
        if self.close_after_provider and not self.closed_once:
            self.current['open'] = 0
            self.closed_once = True


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = Bundle.load()

    def setUp(self):
        self.phone = Phone(self.bundle)
        self.host = ConversationHost(self.phone, self.bundle)

    def test_installed_bundle_is_adopted_without_any_upload(self):
        self.phone.version = 4
        self.phone.local_bundle_id = hashlib.sha256(b''.join(p.blob for p in (*self.bundle.providers,self.bundle.screen))).hexdigest()
        self.phone.current['tag'] = self.bundle.screen.tag
        self.host.prepare()
        self.assertEqual(self.phone.events, [])
        self.host.start()
        self.assertEqual(self.phone.events, [('request', 5, self.bundle.screen.tag)])

    def test_mismatched_installed_bundle_never_falls_back_to_upload(self):
        self.phone.version = 4; self.phone.local_bundle_id = '0'*64
        self.phone.current['tag'] = self.bundle.screen.tag
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.host.prepare()
        self.assertEqual(self.phone.events, [])

    def test_frozen_native_records_decode_across_reply_boundary(self):
        raw=bytearray(200)
        for index in (0,6):
            offset=index*20;raw[offset]=1
            raw[offset+1:offset+7]=bytes([21+index,2,0,255,0,255])
            raw[offset+8]=1
            struct.pack_into('<II',raw,offset+12,0x70000001+index,1234+index)
        self.host.prepared=self.host.start_attempted=True
        def message(package,words,command):
            self.assertEqual(words,25);self.assertIn(command,(6,7))
            return struct.unpack_from('<25I',raw,(command-6)*100)
        with patch.object(self.host,'_message',side_effect=message):
            result=self.host.stop_paths()
        self.assertEqual([r['index'] for r in result],[0,6])
        self.assertEqual([r['client_pid'] for r in result],[1234,1240])
        self.assertEqual(result[1]['tag'],0x70000007)
        self.assertEqual(result[0]['handle'],'150200ff00ff')

    def test_cleanup_rebind_requires_same_session_and_owner_and_never_starts(self):
        self.host.prepare();self.host.start()
        self.phone.serial=SimpleNamespace(closed=True)
        replacement=Phone(self.bundle);replacement.current=dict(self.phone.current)
        replacement.serial=SimpleNamespace(ram_protocol_verified=True)
        identity=(self.phone.state(),123)
        status=self.host.rebind_for_cleanup(replacement,identity)
        self.assertEqual(status['pid'],123)
        self.assertIs(self.host.phone,replacement)
        self.assertEqual(replacement.events,[('request',8,self.bundle.screen.tag)])
        self.assertTrue(self.host.start_attempted)
        with self.assertRaises(RuntimeError):self.host.start()

    def test_cleanup_rebind_rejects_different_session_or_owner(self):
        self.host.prepare();self.host.start();self.phone.serial=SimpleNamespace(closed=True)
        replacement=Phone(self.bundle);replacement.current=dict(self.phone.current)
        replacement.serial=SimpleNamespace(ram_protocol_verified=True)
        identity=(self.phone.state(),999)
        with self.assertRaisesRegex(RuntimeError,'owner changed'):
            self.host.rebind_for_cleanup(replacement,identity)
        self.assertIs(self.host.phone,self.phone)
        replacement.current['sid']+=1;replacement.events.clear()
        with self.assertRaisesRegex(RuntimeError,'identity changed'):
            self.host.rebind_for_cleanup(replacement,(self.phone.state(),123))
        self.assertEqual(replacement.events,[])

    def test_idle_identity_refuses_live_audio_or_negotiated_profile(self):
        self.host.prepare();self.host.start()
        good=dict(phase=2,screen_error=0,error=0,stopping=0,hf_phase=0,
                  sco_phase=0,audio_phase=0,route_phase=0,dsp_phase=1,service_phase=3,pid=123)
        with patch.object(self.host,'status',return_value=good):
            self.assertEqual(self.host.idle_service_identity()[1],123)
        for field in ('hf_phase','sco_phase','audio_phase','route_phase','error'):
            with patch.object(self.host,'status',return_value={**good,field:1}):
                with self.assertRaises(RuntimeError):self.host.idle_service_identity()

    def test_prepare_commits_screen_without_starting_workers_or_audio(self):
        result = self.host.prepare()
        self.assertEqual([r['provider'] for r in result], ['hf', 'dsp', 'route', 'owner'])
        self.assertEqual(self.phone.current['mode'], 1)
        self.assertEqual(self.phone.current['tag'], self.bundle.screen.tag)
        self.assertNotIn(('request', 5, self.bundle.screen.tag), self.phone.events)
        self.host.start()
        self.assertEqual(self.host.status()['phase'], 6)
        self.assertEqual(self.host.stop(), {'stop_posted': True, 'native_cleanup_verified': False})
        self.assertEqual(self.phone.current['mode'], 2)
        with self.assertRaisesRegex(RuntimeError, 'not complete'):
            self.host.release()
        self.phone.phase = 11
        self.assertEqual(self.host.release(), {'native_cleanup_verified': True, 'screen_module_stopped': True})
        self.assertEqual(self.phone.current['mode'], 1)

    def test_running_or_cleanup_module_never_replaced(self):
        for mode in (2, 3):
            phone = Phone(self.bundle)
            phone.current['mode'] = mode
            with self.assertRaises(RuntimeError):
                ConversationHost(phone, self.bundle).prepare()
            self.assertEqual(phone.events, [])

    def test_bad_provider_prevents_remaining_uploads(self):
        self.phone.bad_provider = True
        with self.assertRaisesRegex(RuntimeError, 'not verified'):
            self.host.prepare()
        self.assertEqual([e for e in self.phone.events if e[0] == 'upload'], [('upload', 226)])
        with self.assertRaises(RuntimeError):
            self.host.start()

    def test_back_during_prepare_prevents_next_upload(self):
        self.phone.close_after_provider = True
        with self.assertRaisesRegex(RuntimeError, 'screen changed'):
            self.host.prepare()
        self.assertEqual([e for e in self.phone.events if e[0] == 'upload'], [('upload', 226)])

    def test_new_session_cannot_be_started_by_old_host(self):
        self.host.prepare()
        self.phone.current['sid'] += 1
        before = list(self.phone.events)
        with self.assertRaises(RuntimeError):
            self.host.start()
        self.assertEqual(self.phone.events, before)

    def test_lost_start_ack_is_not_retried_or_force_stopped(self):
        self.host.prepare()
        self.phone.timeout_start = True
        with self.assertRaises(TimeoutError):
            self.host.start()
        before = list(self.phone.events)
        for action in (self.host.start, self.host.prepare, self.host.stop):
            with self.assertRaises(RuntimeError):
                action()
        self.assertEqual(self.phone.events, before)

    def test_Back_completion_uses_resident_STOPPING_to_READY_proof(self):
        self.host.prepare(); self.host.start()
        self.phone.current.update(open=0, mode=3)
        before = list(self.phone.events)
        self.assertEqual(self.host.termination(), {'screen_open': False, 'native_cleanup_verified': False})
        self.phone.current['mode'] = 1
        self.assertEqual(self.host.termination(), {'screen_open': False, 'native_cleanup_verified': True})
        self.assertEqual(self.phone.events, before)
        self.phone.current['sid'] += 1
        with self.assertRaisesRegex(RuntimeError, 'identity changed'):
            self.host.termination()

    def test_repeat_call_reuses_verified_module_without_another_upload(self):
        self.host.prepare(); self.host.start()
        self.phone.current.update(open=0, mode=1)
        self.assertTrue(self.host.termination()['native_cleanup_verified'])
        self.phone.current.update(open=1, sid=4)
        before=list(self.phone.events)
        second=ConversationHost(self.phone,self.bundle)
        self.assertTrue(second.resume(self.host))
        self.assertEqual(self.phone.events,before)
        second.start()
        self.assertEqual([x for x in self.phone.events[len(before):] if x[0]=='upload'],[])

    def test_repeat_cannot_adopt_a_different_phone_or_unfinished_session(self):
        self.host.prepare(); self.host.start()
        self.phone.current.update(open=1,mode=1,sid=4)
        self.assertFalse(ConversationHost(self.phone,self.bundle).resume(self.host))
        self.host.cleanup_verified=True
        self.assertFalse(ConversationHost(Phone(self.bundle),self.bundle).resume(self.host))
        self.phone.current['total']+=4
        self.assertFalse(ConversationHost(self.phone,self.bundle).resume(self.host))

    def test_explicit_restart_requires_cleanup_on_same_connection(self):
        self.host.prepare(); self.host.start()
        self.assertFalse(ConversationHost(self.phone,self.bundle).resume(self.host, explicit_restart=True))
        self.phone.phase=11;self.host.release()
        second=ConversationHost(self.phone,self.bundle)
        self.assertFalse(second.resume(self.host))
        self.assertFalse(ConversationHost(Phone(self.bundle),self.bundle).resume(self.host, explicit_restart=True))
        before=list(self.phone.events)
        self.assertTrue(second.resume(self.host, explicit_restart=True))
        second.start()
        self.assertFalse(any(x[0]=='upload' for x in self.phone.events[len(before):]))

    def test_Mac_stop_racing_Back_does_not_repeat_mutation_or_lose_cleanup(self):
        self.host.prepare(); self.host.start()
        original = self.phone.request
        attempts = []
        def race(op, sid, *args):
            if op == 8 and args[1] == 256:
                attempts.append(op)
                self.phone.current.update(open=0, mode=3, error=1)
                raise ResidentError(1, 8, 0, 'Screen/session not ready')
            return original(op, sid, *args)
        self.phone.request = race
        self.assertTrue(self.host.stop()['stop_raced_with_Back'])
        self.assertFalse(self.host.failed)
        self.assertFalse(self.host.termination()['native_cleanup_verified'])
        self.phone.current['mode'] = 1
        self.assertTrue(self.host.termination()['native_cleanup_verified'])
        with self.assertRaises(RuntimeError): self.host.stop()
        self.assertEqual(attempts, [8])

    def test_release_status_racing_Back_accepts_only_same_closed_READY(self):
        from bluetooth_ram_transport import AtCommandRejected
        self.host.prepare();self.host.start();self.phone.phase=11
        before=len(self.phone.events)
        def closed_status():
            self.phone.current.update(open=0, mode=1)
            raise AtCommandRejected('Result read raced with Back')
        self.host.status=closed_status
        self.assertTrue(self.host.release()['native_cleanup_verified'])
        self.assertEqual(self.phone.events[before:],[])

    def test_release_does_not_accept_closed_pending_cleanup(self):
        self.host.prepare();self.host.start();self.phone.current.update(open=0,mode=3)
        with self.assertRaisesRegex(RuntimeError,'not complete'):self.host.release()

    def test_tampered_package_is_rejected_before_phone_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for directory in ('conversation-providers', 'conversation-screen'):
                source = ROOT / 'build' / directory
                for path in source.rglob('*'):
                    if path.is_file() and path.suffix in ('.json', '.ram'):
                        destination = root / 'build' / directory / path.relative_to(source)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, destination)
            path = root / 'build/conversation-providers/hf/provisioner.ram'
            data = bytearray(path.read_bytes()); data[40] ^= 1; path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, 'Unverified provisioner'):
                Bundle.load(root)
        self.assertEqual(self.phone.events, [])


if __name__ == '__main__':
    unittest.main()
