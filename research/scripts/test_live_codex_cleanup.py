import unittest
from unittest.mock import Mock, patch

import probe_live_codex_call as host
from bt_hf_capsule_host import FIELDS
from test_route_mic_speaking_snapshot import Tests as Samples


class Tests(unittest.TestCase):
    def close(self, *, phases=None, dsp=None, route=None, report=None, stop_error=None, progress=None):
        self.report=report if report is not None else {'DSP_start_attempted':True}
        self.hf=Mock(return_value=dict.fromkeys(FIELDS,0))
        if stop_error:self.hf.side_effect=stop_error
        steps=iter(phases or [dict(phase=0,error=0),dict(phase=5,error=0)])
        def fixed(_p,_sid,command,*_args,**_kw):
            return (progress if progress is not None else dict(used=1)) if command==65 else next(steps)
        with patch.object(host,'fixed',side_effect=fixed), \
             patch.object(host,'hf_snapshot',self.hf), \
             patch.object(host,'dsp_snapshot',return_value=dsp or Samples().good()), \
             patch.object(host,'route_snapshot',return_value=route or dict.fromkeys(('phase','error','native_status','busy','held','touched'),0)):
            host.ordered_close(Mock(),3,self.report,sleep=lambda _:None)

    def test_natural_completion_restores_before_baseline_upload(self):
        self.close();self.assertTrue(self.report['ordered_stop_verified'])
        self.assertEqual([x.args[2] if len(x.args)>2 else 0 for x in self.hf.call_args_list],[2,0,16])

    def test_already_stopping_is_not_cancelled_twice(self):
        self.close(phases=[dict(phase=1,error=0),dict(phase=3,error=0),dict(phase=5,error=0)])
        self.assertTrue(self.report['ordered_stop_verified'])
        self.assertNotIn('stop_attempted',self.report)

    def test_lost_cancel_reply_is_never_retried(self):
        with self.assertRaises(TimeoutError):self.close(stop_error=TimeoutError('lost'))
        self.assertEqual(self.hf.call_count,1)
        self.assertNotIn('ordered_stop_verified',self.report)

    def test_pinned_coordinator_blocks_completion(self):
        with self.assertRaisesRegex(RuntimeError,'pinned'):
            self.close(phases=[dict(phase=6,error=3),dict(phase=6,error=3)])
        self.hf.assert_not_called()

    def test_dirty_or_unverified_DSP_blocks_completion(self):
        for index,value in ((1,6),(2,0),(4,0),(7,74)):
            sample=Samples().good();sample['samples'][index]=value
            with self.assertRaisesRegex(RuntimeError,'restoration'):self.close(dsp=sample)
            self.assertNotIn('ordered_stop_verified',self.report)

    def test_cancelled_completion_is_accepted_after_full_restore(self):
        sample=Samples().good();sample.update(outcome=3,cancel=1)
        self.close(dsp=sample);self.assertTrue(self.report['ordered_stop_verified'])

    def test_route_still_held_blocks_completion(self):
        route=dict.fromkeys(('phase','error','native_status','busy','held','touched'),0);route['held']=1
        with self.assertRaisesRegex(RuntimeError,'Route'):self.close(route=route)

    def test_unconfirmed_start_is_not_assumed_to_have_done_nothing(self):
        sample=Samples().good();sample['samples']=[0]*8
        with self.assertRaises(RuntimeError):
            self.close(dsp=sample)

    def test_refused_request_requires_exact_unchanged_snapshot_and_zero_progress(self):
        sample=Samples().good();sample.update(outcome=2,calls=0,auc_calls=0)
        sample['samples']=[0]*8
        report=dict(DSP_start_attempted=True,DSP_before=dict(sample))
        self.close(dsp=sample,report=report,progress=dict.fromkeys(host.PROGRESS,0))
        self.assertTrue(report['DSP_start_refused_without_mutation'])
        self.assertTrue(report['ordered_stop_verified'])
        for field in host.PROGRESS:
            report=dict(DSP_start_attempted=True,DSP_before=dict(sample))
            progress=dict.fromkeys(host.PROGRESS,0);progress[field]=1
            with self.assertRaises(RuntimeError):self.close(dsp=sample,report=report,progress=progress)


if __name__=='__main__':unittest.main()
