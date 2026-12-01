"""Host cleanup even after capture errors, without another handset request."""
import unittest
from probe_coreaudio_sco import close_local_audio
class Tests(unittest.TestCase):
    def run_case(self,phases,report=None):
        report={} if report is None else report;calls=[]
        def read(cmd):
            calls.append(cmd)
            d={str(i):0 for i in range(32)}
            if cmd==16:d['21']=phases.pop(0) if len(phases)>1 else phases[0]
            return d
        return report,calls,lambda:close_local_audio(read,report,sleep=lambda _:None)
    def test_closes_after_exception_with_late_open_response(self):
        report,calls,run=self.run_case([1,1,3,0],{'error':'capture failed'})
        run();self.assertEqual(calls.count(15),1);self.assertEqual(report['local_audio_final']['phase'],0)
        self.assertEqual(report['error'],'capture failed')
    def test_already_closed_sends_no_close(self):
        _,calls,run=self.run_case([0]);run();self.assertNotIn(15,calls)
    def test_held_owner_never_retries(self):
        _,calls,run=self.run_case([4])
        with self.assertRaisesRegex(RuntimeError,'ownership retained'):run()
        self.assertNotIn(15,calls)
    def test_ambiguous_close_is_not_repeated(self):
        _,calls,run=self.run_case([3],{'local_audio_stop_requested':'attempted'})
        with self.assertRaisesRegex(RuntimeError,'not confirmed'):run()
        self.assertNotIn(15,calls)
    def test_close_rejection_retains_owner(self):
        _,calls,run=self.run_case([2,4])
        with self.assertRaisesRegex(RuntimeError,'ownership retained'):run()
        self.assertEqual(calls.count(15),1)
if __name__=='__main__':unittest.main()
