"""Supervisor sequencing/failure tests. Hardware/remote voice are simulated."""
from collections import deque
import unittest

from bluetooth_conversation import CallRunner, CleanupHeld, PhoneRecoveryRequired


def frame(phase=2, *, hf=0, service=3, closed=False, done=False):
    return dict(screen_open=not closed, native_cleanup_verified=done,
                status={} if closed else dict(phase=phase, hf_phase=hf, service_phase=service, stopping=0))


class Host:
    def __init__(self, log, frames):
        self.log, self.frames = log, deque(frames)
        self.stop_attempted = self.failed = False
        self.start_attempted = False
    def start(self): self.log.append('native_start'); self.start_attempted = True
    def termination(self):
        if not self.frames: raise RuntimeError('No scripted observation')
        value = self.frames.popleft()
        if isinstance(value, Exception): raise value
        if value['native_cleanup_verified']: self.log.append('native_cleanup_verified')
        return value
    def stop(self):
        assert not self.stop_attempted
        self.stop_attempted = True; self.log.append('native_stop')
    def release(self): self.log.append('screen_release')


class Voice:
    def __init__(self, log):
        self.log = log; self.events = {'network_ready'}; self.ended = False
        self.polls = 0; self.backend_end_at = None
    def wait(self, event, timeout, cancelled=lambda: False):
        self.log.append('wait_' + event)
        if event == 'audio_ready': self.events.add(event)
    def poll(self):
        self.polls += 1
        if self.backend_end_at == self.polls: self.events.add('audio_held_for_cleanup')
        return set(self.events)
    def command(self, command): self.log.append('voice_' + command)
    def finished(self): return self.ended
    def reap(self): self.log.append('voice_reap'); self.ended = True


class Control:
    def __init__(self, log): self.log = log
    def gateway(self, action):
        self.log.append('gateway_' + action)
        return dict(phase='closed' if action == 'close' else 'connecting',
                    accepted=True, record_checked=True, audio_proven=False)


class Clock:
    def __init__(self): self.now = 0
    def __call__(self): return self.now
    def sleep(self, seconds): self.now += seconds


class Tests(unittest.TestCase):
    def runner(self, frames, **kwargs):
        self.log = []; self.clock = Clock()
        self.host = Host(self.log, frames); self.voice = Voice(self.log)
        return CallRunner(self.host, Control(self.log), self.voice,
                          clock=self.clock, sleep=self.clock.sleep, endpoint=lambda: True,
                          notify=lambda *a, **kw: None, **kwargs)

    def assert_order(self, first, second):
        self.assertLess(self.log.index(first), self.log.index(second), self.log)

    def test_Back_closes_only_after_native_cleanup_and_never_uses_USB(self):
        runner = self.runner([frame(service=1), frame(), frame(hf=5), frame(6, hf=5),
                              frame(closed=True), frame(closed=True, done=True)])
        report = runner.run()
        self.assertTrue(report['native_cleanup_verified']); self.assertFalse(report['USB_used'])
        self.assert_order('native_start', 'gateway_start')
        self.assert_order('gateway_start', 'voice_start')
        self.assert_order('voice_stop', 'native_cleanup_verified')
        self.assert_order('native_cleanup_verified', 'voice_release')
        self.assert_order('native_cleanup_verified', 'gateway_close')
        self.assertNotIn('native_stop', self.log)
        self.assertNotIn('screen_release', self.log)

    def test_backend_end_requests_native_stop_then_holds_until_DONE(self):
        runner = self.runner([frame(), frame(hf=5), frame(6, hf=5), frame(7), frame(11, done=True)])
        self.voice.backend_end_at = 3
        report=runner.run()
        self.assertEqual(report['stop_trigger']['causes'],['voice_audio_stopped'])
        self.assertEqual(report['stop_trigger']['phase'],6)
        self.assertEqual(self.log.count('native_stop'), 1)
        self.assert_order('native_stop', 'native_cleanup_verified')
        self.assert_order('native_cleanup_verified', 'voice_release')
        self.assert_order('voice_release', 'screen_release')

    def test_native_stop_is_not_reported_as_desktop_request(self):
        runner=self.runner([frame(),frame(hf=5),frame(6,hf=5),frame(7),frame(11,done=True)])
        report=runner.run()
        self.assertEqual(report['stop_trigger']['causes'],['native_stopping'])
        self.assertTrue(report['native_cleanup_verified'])

    def test_explicit_desktop_stop_is_retained_before_native_cleanup(self):
        checks=iter([False,False,False,False,True,True])
        runner=self.runner([frame(),frame(hf=5),frame(6,hf=5),frame(7),frame(11,done=True)],
                           stop_requested=lambda:next(checks,True))
        report=runner.run()
        self.assertIn('desktop_stop_requested',report['stop_trigger']['causes'])
        self.assertTrue(report['native_cleanup_verified'])

    def test_retains_first_stop_trigger_and_DSP_guard_evidence(self):
        runner = self.runner([frame(), frame(hf=5), frame(6, hf=5), frame(7), frame(11, done=True)])
        self.host.path_diagnostics = lambda: {'audio_active': 1}
        self.host.route_diagnostics = lambda: {'cached_available': True, 'details': {'backup_4': 1}}
        self.host.dsp_diagnostics = lambda: {'sample_0': 16, 'sample_2': 1}
        self.host.stop_diagnostics = lambda: {'reason': 6, 'audio_active': 2}
        self.host.stop_paths = lambda: [{'index': 1, 'client_pid': 1234}]
        self.host.stock_audio_process = lambda: {'pid': 65762, 'valid': True, 'name': 'Fixture'}
        report = runner.run()
        self.assertEqual(report['stop_snapshots'], [{'reason': 6, 'audio_active': 2}])
        self.assertEqual(report['dsp_snapshots'], [{'sample_0': 16, 'sample_2': 1}])
        self.assertEqual(report['stop_path_records'], [[{'index': 1, 'client_pid': 1234}]])
        self.assertEqual(report['route_snapshots'],
                         [{'cached_available': True, 'details': {'backup_4': 1}}])

    def test_route_read_racing_Back_waits_for_real_cleanup_proof(self):
        from conversation_ram_host import ScreenStateChanged
        runner=self.runner([frame(6,hf=5),frame(11,done=True)])
        self.host.path_diagnostics=lambda: {'audio_active':1}
        def closed():raise ScreenStateChanged('Back closed screen')
        self.host.route_diagnostics=closed
        report=runner.run()
        self.assertEqual(report['route_read_errors'],['Back closed screen'])
        self.assertTrue(report['native_cleanup_verified'])
        self.assert_order('native_cleanup_verified','voice_release')

    def test_pinned_route_evidence_saved_without_attempting_repair(self):
        runner=self.runner([frame(12)])
        self.host.path_diagnostics=lambda: {'route_error':7}
        self.host.route_diagnostics=lambda: {'details': {'backup_4':0,'current_4':1}}
        self.host.dsp_diagnostics=lambda: {'phase':5}
        with self.assertRaises(CleanupHeld):runner.run()
        self.assertEqual(runner.report['route_snapshots'],[{'details': {'backup_4':0,'current_4':1}}])
        self.assertNotIn('native_stop',self.log);self.assertNotIn('voice_release',self.log)

    def test_stop_before_profile_ready_never_opens_microphone(self):
        runner = self.runner([frame(service=1), frame(7), frame(11, done=True)], stop_requested=lambda: True)
        runner.run()
        self.assertNotIn('voice_start', self.log); self.assertNotIn('gateway_start', self.log)
        self.assertNotIn('native_start', self.log); self.assertNotIn('native_stop', self.log)
        self.assertIn('voice_reap', self.log)

    def test_fast_native_stop_keeps_first_reason_even_when_STOP_DSP_was_missed(self):
        for phases in ((3, 9, 11), (3, 11)):
            with self.subTest(phases=phases):
                runner = self.runner([frame(p, done=p == 11) for p in phases])
                self.host.stop_diagnostics = lambda: {'reason': 11, 'phase': 4}
                self.host.dsp_diagnostics = lambda: {'seen': 1, 'sample_0': 2}
                self.host.stop_paths = lambda: []
                self.host.stock_audio_process = lambda: {'valid': True}
                report = runner.run()
                self.assertEqual(report['stop_snapshots'], [{'reason': 11, 'phase': 4}])
                self.assertEqual(report['dsp_snapshots'], [{'seen': 1, 'sample_0': 2}])
                self.assertFalse(report['voice_call_reached'])
                self.assertTrue(report['native_cleanup_verified'])
                self.assert_order('native_cleanup_verified', 'voice_release')

    def test_terminal_diagnostic_failure_does_not_block_verified_cleanup(self):
        runner = self.runner([frame(11, done=True)])
        def failed_read(): raise OSError('screen closed during diagnostic read')
        self.host.stop_diagnostics = failed_read
        report = runner.run()
        self.assertEqual(report['stop_diagnostics_read_error'], 'screen closed during diagnostic read')
        self.assertTrue(report['native_cleanup_verified'])
        self.assertIn('voice_release', self.log)

    def test_pinned_native_cleanup_retains_endpoint(self):
        runner = self.runner([frame(), frame(hf=5), frame(6, hf=5), frame(12)])
        with self.assertRaises(CleanupHeld): runner.run()
        self.assertIn('voice_stop', self.log)
        for action in ('voice_release', 'voice_reap', 'gateway_close', 'screen_release'):
            self.assertNotIn(action, self.log)

    def test_lost_control_response_never_repeats_start_or_force_closes(self):
        runner = self.runner([frame(), frame(hf=5), TimeoutError('Reply lost')])
        with self.assertRaises(CleanupHeld): runner.run()
        self.assertEqual(self.log.count('native_start'), 1)
        self.assertNotIn('native_stop', self.log)
        self.assertNotIn('voice_release', self.log); self.assertNotIn('gateway_close', self.log)

    def test_late_cleanup_proof_releases_held_session(self):
        runner = self.runner([frame(), frame(hf=5), TimeoutError('Reply lost'),
                              frame(closed=True), frame(closed=True, done=True)])
        with self.assertRaises(CleanupHeld): runner.run()
        runner.await_cleanup()
        self.assertEqual(self.log.count('native_start'), 1)
        self.assertEqual(self.log.count('voice_release'), 1)
        self.assert_order('native_cleanup_verified', 'voice_release')

    def test_gateway_does_not_start_until_service_publication(self):
        runner = self.runner([frame(service=1), frame(service=2), frame(service=3), frame(hf=0),
                              frame(hf=5), frame(6, hf=5), frame(closed=True, done=True)])
        runner.run()
        self.assertEqual(self.log.count('gateway_start'), 1)
        self.assertEqual(self.log.count('voice_start'), 1)
        self.assertGreaterEqual(self.log.count('gateway_status'), 2)

    def test_connection_timeout_is_not_reported_as_successful_voice_call(self):
        runner = self.runner([frame()] * 365 + [frame(11, done=True)])
        report = runner.run()
        self.assertEqual(report['status'], 'connection_timed_out')
        self.assertFalse(report['audio_started'])
        self.assertTrue(report['native_cleanup_verified'])
        self.assertEqual(self.log.count('native_stop'), 1)
        self.assertNotIn('voice_start', self.log)

    def test_audio_endpoint_without_TALK_is_not_a_completed_call(self):
        runner = self.runner([frame(), frame(hf=5), frame(7), frame(11, done=True)])
        self.host.dsp_diagnostics = lambda: {'sample_0': 4, 'monitor_writes': 0}
        self.host.stop_diagnostics = lambda: {'reason': 5}
        self.host.stop_paths = lambda: []
        self.host.stock_audio_process = lambda: {'valid': True}
        report = runner.run()
        self.assertTrue(report['audio_started'])
        self.assertFalse(report['voice_call_reached'])
        self.assertTrue(report['needs_phone_restart'])
        self.assertEqual(report['status'], 'call_setup_failed')
        self.assert_order('native_cleanup_verified', 'voice_release')

    def test_late_Mac_close_does_not_repeat_native_cleanup_or_reap_voice_twice(self):
        runner = self.runner([frame(), frame(hf=5), frame(6, hf=5), frame(11, done=True)])
        class DelayedClose(Control):
            closing = False
            acknowledged = False
            def gateway(self, action):
                self.log.append('gateway_' + action)
                if action == 'close': self.closing = True
                return dict(phase=('closed' if self.acknowledged else 'closing') if self.closing else 'connecting',
                            accepted=True, record_checked=True, audio_proven=False)
        control = DelayedClose(self.log); runner.control = control
        with self.assertRaises(CleanupHeld): runner.run()
        self.assertEqual(runner.report['status'], 'mac_cleanup_held')
        self.assertTrue(runner.report['native_cleanup_verified'])
        self.assertNotIn('screen_release', self.log)
        control.acknowledged = True
        report = runner.await_cleanup()
        self.assertEqual(report['status'], 'call_ended')
        self.assertEqual(self.log.count('gateway_close'), 1)
        self.assertEqual(self.log.count('voice_reap'), 1)
        self.assertEqual(self.log.count('screen_release'), 1)

    def test_rearm_phases_are_startup_and_can_reach_voice(self):
        runner = self.runner([frame(13, service=0), frame(14, service=0),
                              frame(), frame(hf=5), frame(6, hf=5), frame(11, done=True)])
        result = runner.run()
        self.assertEqual(result['status'], 'call_ended')
        self.assertNotIn('native_stop', self.log)
        self.assertEqual(self.log.count('gateway_start'), 1)
        self.assertIn('voice_start', self.log)

    def test_cancel_during_rearm_posts_stop_once_and_waits(self):
        runner = self.runner([frame(13, service=0), frame(14, service=0),
                              frame(7, service=0), frame(11, done=True)],
                             stop_requested=lambda: self.host.start_attempted)
        self.assertTrue(runner.run()['native_cleanup_verified'])
        self.assertEqual(self.log.count('native_stop'), 1)
        self.assertNotIn('gateway_start', self.log)
        self.assertNotIn('voice_start', self.log)

    def test_setup_failure_keeps_reason_and_waits_for_native_cleanup_without_audio(self):
        runner = self.runner([frame(), frame(), frame(), frame(7), frame(11, done=True)])
        class FailedGateway(Control):
            def gateway(self, action):
                value = super().gateway(action)
                if action == 'status': value.update(phase='failed', error='Exact setup failure')
                return value
        runner.control = FailedGateway(self.log)
        with self.assertRaisesRegex(CleanupHeld, 'Exact setup failure'): runner.run()
        self.assertEqual(runner.report['last_gateway_status']['error'], 'Exact setup failure')
        self.voice.ended = True
        report = runner.await_cleanup()
        self.assertTrue(report['native_cleanup_verified'])
        self.assertEqual(report['status'], 'cancelled_before_audio')
        self.assertEqual(self.log.count('native_stop'), 1)
        self.assertNotIn('voice_start', self.log)


    def test_explicit_disconnect_bounds_unconfirmed_cleanup_without_native_retry(self):
        runner=self.runner([frame(), frame(hf=5), frame(6,hf=5), frame(12)])
        with self.assertRaises(CleanupHeld): runner.run()
        runner.stop_requested=lambda:True
        with self.assertRaises(PhoneRecoveryRequired): runner.await_cleanup()
        self.assertGreaterEqual(self.clock.now,10)
        self.assertLess(self.clock.now,12)
        self.assertFalse(runner.report['native_cleanup_verified'])
        self.assertTrue(runner.report['needs_phone_restart'])
        self.assertEqual(self.log.count('voice_reap'),1)
        self.assertEqual(self.log.count('native_start'),1)
        self.assertNotIn('gateway_close',self.log)
        self.assertNotIn('screen_release',self.log)

    def test_late_cleanup_wins_over_user_disconnect_within_grace_period(self):
        runner=self.runner([frame(),frame(hf=5),frame(6,hf=5),frame(12),frame(11,done=True)])
        with self.assertRaises(CleanupHeld): runner.run()
        runner.stop_requested=lambda:True
        result=runner.await_cleanup()
        self.assertTrue(result['native_cleanup_verified'])
        self.assertFalse(result['needs_phone_restart'])
        self.assertEqual(self.log.count('voice_reap'),1)

    def test_ended_audio_child_reports_restart_instead_of_traceback_and_wait(self):
        runner=self.runner([frame(),frame(hf=5),frame(6,hf=5),frame(12)])
        with self.assertRaises(CleanupHeld): runner.run()
        self.voice.ended=True
        with self.assertRaises(PhoneRecoveryRequired):runner.await_cleanup()
        self.assertTrue(runner.report['audio_child_already_ended'])
        self.assertEqual(runner.report['status'],'phone_restart_required')

    def test_old_DONE_during_restart_is_startup_not_cleanup(self):
        stale=frame(11,service=0);stale['restart_pending']=True
        runner=self.runner([stale,frame(13,service=0),frame(14,service=0),
                            frame(),frame(hf=5),frame(6,hf=5),frame(11,done=True)])
        result=runner.run()
        self.assertTrue(result['voice_call_reached'])
        self.assertNotIn('native_stop',self.log)
        self.assert_order('voice_start','voice_stop')
        self.assert_order('native_cleanup_verified','voice_release')

    def test_cancel_during_network_wait_never_starts_handset(self):
        runner=self.runner([])
        def cancel_wait(*args,**kwargs):
            self.assertIn('cancelled',kwargs)
            raise InterruptedError('cancelled')
        self.voice.wait=cancel_wait
        result=runner.run()
        self.assertEqual(result['status'],'cancelled_before_audio')
        self.assertNotIn('native_start',self.log)
        self.assertIn('voice_reap',self.log)


if __name__ == '__main__': unittest.main()
