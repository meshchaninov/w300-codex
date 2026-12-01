"""Generation proof using the real host parser, without firmware or hardware."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from conversation_ram_host import ConversationHost

class Tests(unittest.TestCase):
    def setUp(self):
        self.state=dict(open=1,mode=2,sid=4,tag=100,error=0)
        self.phone=SimpleNamespace(state=lambda:dict(self.state))
        self.host=ConversationHost(self.phone,SimpleNamespace(screen=SimpleNamespace(tag=100)))
        self.host.sid=4;self.host.prepared=True;self.host.start_attempted=True
        self.phase=11;self.reason=0
        def message(package,words,command=0):
            if command==5:return (self.reason,0,0,0,0,0,0,0)
            return (0,0,self.phase,0,123,0,5,0,0,0,0,0)
        self.host._message=Mock(side_effect=message)

    def test_stale_done_cannot_release_new_generation(self):
        first=self.host.termination()
        self.assertFalse(first['native_cleanup_verified']);self.assertTrue(first['restart_pending'])
        with self.assertRaisesRegex(RuntimeError,'not complete'):self.host.release()
        self.phase=13
        next_state=self.host.termination()
        self.assertFalse(next_state['restart_pending']);self.assertFalse(next_state['native_cleanup_verified'])
        self.phase=11
        self.assertTrue(self.host.termination()['native_cleanup_verified'])

    def test_fast_failed_start_accepts_fresh_frozen_stop_without_missing_intermediate_phase(self):
        self.assertTrue(self.host.termination()['restart_pending'])
        self.reason=8
        result=self.host.termination()
        self.assertTrue(result['native_cleanup_verified'])
        self.assertFalse(result['restart_pending'])

    def test_back_during_observed_pending_restart_does_not_fake_cleanup(self):
        self.host.termination()
        self.state.update(open=0,mode=1)
        self.assertFalse(self.host.termination()['native_cleanup_verified'])

if __name__=='__main__':unittest.main()
