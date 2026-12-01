import unittest
from bluetooth_debug_console import ProfileWindow,Silent

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=0;self.events=[];self.reads=0
        def inventory():self.reads+=1;return {'available':False}
        self.window=ProfileWindow(lambda *a,**kw:self.events.append((a,kw)),
                                  clock=lambda:self.now,inventory=inventory)
    def test_profile_ready_is_observed_for_ten_seconds_not_stopped_immediately(self):
        self.now=2;self.window.observe('phone_status',{'hf_phase':5})
        self.assertFalse(self.window.stop_requested());self.assertEqual(self.reads,1)
        self.now=3;self.window.observe('phone_status',{'hf_phase':5})
        self.assertFalse(self.window.stop_requested());self.assertEqual(self.reads,1)
        self.now=5;self.assertFalse(self.window.stop_requested());self.assertEqual(self.reads,2)
        self.now=12;self.assertTrue(self.window.stop_requested())
    def test_no_endpoint_inspection_before_ready_and_bounded_total_wait(self):
        self.now=39;self.window.observe('phone_status',{'hf_phase':1})
        self.assertFalse(self.window.stop_requested());self.assertEqual(self.reads,0)
        self.now=40;self.assertTrue(self.window.stop_requested());self.assertEqual(self.reads,0)
    def test_diagnostic_refuses_audio_start(self):
        with self.assertRaisesRegex(RuntimeError,'disabled'):Silent().command('start')
if __name__=='__main__':unittest.main()
