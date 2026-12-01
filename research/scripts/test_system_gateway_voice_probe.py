import io
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from probe_system_gateway_bluetooth import observe_voice,wait_for_voice_start,wait_for_prepared_start

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=0;self.events=[]
        self.voice=SimpleNamespace(finished=lambda:False,poll=lambda:set())
    def sleep(self,n):self.now+=n
    def host(self,phase=6,closed=False):
        return SimpleNamespace(termination=lambda:dict(screen_open=not closed,
            native_cleanup_verified=closed,status=dict(phase=phase,hf_phase=5)),path_diagnostics=lambda:{})
    def save(self,event,**fields):self.events.append(event)
    def test_call_is_bounded_from_native_TALK(self):
        observe_voice(self.host(),self.voice,self.save,clock=lambda:self.now,sleep=self.sleep)
        self.assertEqual(self.now,20);self.assertEqual(self.events.count('voice_call_active'),1)
    def test_audio_setup_timeout_is_bounded(self):
        with self.assertRaises(TimeoutError):
            observe_voice(self.host(2),self.voice,self.save,clock=lambda:self.now,sleep=self.sleep)
        self.assertEqual(self.now,15)
    def test_Back_and_backend_end_return_for_ordered_cleanup(self):
        observe_voice(self.host(closed=True),self.voice,self.save)
        self.voice.finished=lambda:True
        observe_voice(self.host(),self.voice,self.save)
    def test_only_explicit_start_passes_ready_gate(self):
        for line,accepted in [('start\n',True),('stop\n',False),('',False)]:
            with patch('probe_system_gateway_bluetooth.sys.stdin',io.StringIO(line)),patch(
                    'probe_system_gateway_bluetooth.select.select',return_value=([1],[],[])):
                if accepted:wait_for_voice_start(self.host(),self.voice,self.save)
                else:
                    with self.assertRaises(RuntimeError):wait_for_voice_start(self.host(),self.voice,self.save)
    def test_phone_closed_before_start_refuses_voice(self):
        with self.assertRaises(RuntimeError):wait_for_voice_start(self.host(closed=True),self.voice,self.save)
    def test_pinned_DSP_collects_cached_snapshot_before_cleanup(self):
        for phase in (7,12):
            h=self.host(phase);reads=[]
            h.dsp_diagnostics=lambda: reads.append(1) or dict(phase=6,error=5)
            observe_voice(h,self.voice,self.save)
            self.assertEqual(reads,[1])
            self.assertIn('dsp_cached_diagnostics',self.events)
    def test_prepared_gate_checks_idle_screen_without_starting_native_audio(self):
        calls=[];h=SimpleNamespace(ready_for_start=lambda:calls.append('read'))
        with patch('probe_system_gateway_bluetooth.sys.stdin',io.StringIO('start\n')),patch(
                'probe_system_gateway_bluetooth.select.select',return_value=([1],[],[])):
            wait_for_prepared_start(h,self.voice,self.save)
        self.assertEqual(calls,['read'])
if __name__=='__main__':unittest.main()
