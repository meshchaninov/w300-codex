"""Offline idle-reconnect ownership and failure tests; no handset commands."""
import threading
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import bluetooth_conversation as supervisor
from bluetooth_conversation import reconnect_idle


class Control:
    def __init__(self): self.closed = 0
    def close(self): self.closed += 1


class Tests(unittest.TestCase):
    def setUp(self):
        self.old = Control(); self.new = Control(); self.stop = threading.Event()
        self.events = []; self.created = 0; self.identified = 0

    def serial(self, **kwargs):
        self.created += 1
        self.assertEqual(kwargs, {'ready_timeout': 30})
        return self.new

    def phone(self, control):
        self.assertIs(control, self.new)
        def identify(): self.identified += 1
        return SimpleNamespace(identify=identify, version=3)

    def run_reconnect(self, previous=None, **kwargs):
        options = dict(serial_factory=self.serial, phone_factory=self.phone,
                       notify=lambda event, **values: self.events.append((event, values)))
        options.update(kwargs)
        return reconnect_idle(self.old, previous, self.stop, **options)

    def test_confirmed_cleanup_discards_old_ownership_and_reidentifies(self):
        result = self.run_reconnect(SimpleNamespace(cleanup_verified=True))
        self.assertIs(result[0], self.new)
        self.assertEqual((self.created, self.identified, self.old.closed, self.new.closed), (1, 1, 1, 0))
        self.assertTrue(self.events[-1][1]['previous_ownership_discarded'])
        self.assertFalse(self.events[-1][1]['audio_started'])

    def test_uncertain_previous_call_does_not_even_close_transport(self):
        with self.assertRaisesRegex(RuntimeError, 'verified native cleanup'):
            self.run_reconnect(SimpleNamespace(cleanup_verified=False))
        self.assertEqual((self.created, self.old.closed), (0, 0))

    def test_failed_identity_is_not_retried_and_candidate_is_closed(self):
        def bad_phone(control):
            def identify(): raise ValueError('Wrong firmware')
            return SimpleNamespace(identify=identify)
        with self.assertRaisesRegex(ValueError, 'Wrong firmware'):
            self.run_reconnect(phone_factory=bad_phone)
        self.assertEqual((self.created, self.new.closed), (1, 1))

    def test_disconnect_during_identification_can_retry_after_idle_delay(self):
        class Stop:
            def is_set(self): return False
            def wait(self, delay):
                self.delay = delay
                return False
        self.stop = Stop()
        failed = Control()
        def serial(**kwargs):
            self.created += 1
            return failed if self.created == 1 else self.new
        def phone(control):
            if control is failed:
                def identify(): raise EOFError('Disconnected')
                return SimpleNamespace(identify=identify)
            return self.phone(control)
        result = self.run_reconnect(serial_factory=serial, phone_factory=phone)
        self.assertIs(result[0], self.new)
        self.assertEqual((failed.closed, self.new.closed, self.stop.delay), (1, 0, 5))

    def test_stop_during_identify_closes_new_idle_connection(self):
        def phone(control):
            return SimpleNamespace(identify=self.stop.set, version=3)
        self.assertIsNone(self.run_reconnect(phone_factory=phone))
        self.assertEqual(self.new.closed, 1)

    def test_stop_during_failed_connect_wait_exits_without_retry(self):
        def failed(**kwargs):
            self.created += 1
            self.stop.set()
            raise TimeoutError('Phone unavailable')
        self.assertIsNone(self.run_reconnect(serial_factory=failed))
        self.assertEqual(self.created, 1)


class MainLoopTests(unittest.TestCase):
    def exercise(self, preparation_error=False):
        stop = threading.Event(); calls = []; old = Control(); new = Control()
        state = dict(sid=1, open=1, mode=0)
        class Phone:
            version = 3
            def __init__(self): self.polls = 0
            def identify(self): calls.append('identify')
            def state(self):
                self.polls += 1
                if self.polls > 1: raise EOFError('Idle disconnect')
                return state.copy()
        first, second = Phone(), Phone()
        class Host:
            def __init__(self, phone, bundle):
                self.phone = phone; self.cleanup_verified = False
            def prepare(self):
                calls.append('prepare')
                if preparation_error: raise TimeoutError('Lost upload acknowledgement')
            def resume(self, previous):
                raise AssertionError('Must discard ownership across reconnect')
        class Voice:
            history = []
            def __init__(self, output): pass
        class Runner:
            def __init__(self, host, *args, **kwargs):
                self.host = host; self.report = dict(status='call_ended', voice_call_reached=True, needs_phone_restart=False)
            def run(self):
                calls.append('call')
                self.host.cleanup_verified = True
                if calls.count('call') == 2: stop.set()
        def reconnect(control, previous, stopping):
            self.assertIs(control, old)
            self.assertTrue(previous.cleanup_verified)
            calls.append('reconnect')
            return new, second
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(supervisor, 'ROOT', Path(directory)), \
             patch.object(supervisor.Bundle, 'load', return_value=object()), \
             patch.object(supervisor, 'BluetoothRamSerial', return_value=old), \
             patch.object(supervisor, 'RamPhone', return_value=first), \
             patch.object(supervisor, 'ConversationHost', Host), \
             patch.object(supervisor, 'VoiceProcess', Voice), \
             patch.object(supervisor, 'CallRunner', Runner), \
             patch.object(supervisor, 'reconnect_idle', side_effect=reconnect) as recovery, \
             patch.object(supervisor.threading, 'Event', return_value=stop), \
             patch.object(supervisor.signal, 'signal'), \
             patch.object(supervisor.os, 'umask'), \
             patch.object(supervisor, 'emit'), \
             patch.object(supervisor.sys, 'argv', ['supervisor', '--run']):
            if preparation_error:
                with self.assertRaisesRegex(TimeoutError, 'Lost upload acknowledgement'):
                    supervisor.main()
                recovery.assert_not_called()
            else:
                supervisor.main()
                self.assertEqual(calls, ['identify', 'prepare', 'call', 'reconnect', 'prepare', 'call'])
        return calls

    def test_new_connection_rechecks_same_sid_instead_of_skipping_rebooted_phone(self):
        self.exercise()

    def test_lost_provisioning_command_is_never_retried_as_idle_disconnect(self):
        self.assertEqual(self.exercise(preparation_error=True), ['identify', 'prepare'])


if __name__ == '__main__': unittest.main()
