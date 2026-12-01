import unittest
from unittest.mock import Mock,patch
import bt_hf_mic_cancel_snapshot as host
from bt_hf_capsule_host import FIELDS
from test_route_mic_speaking_snapshot import Tests as Samples
class Tests(unittest.TestCase):
    def result(self):
        s=Samples().good();s.update(cancel=1,outcome=3);return s
    def invoke(self,final=None,start_error=None,progress=None,cleanup=None):
        before=self.result();before['samples']=[0]*8;before['cancel']=0;before['outcome']=2
        hf=dict.fromkeys(FIELDS,0)
        ds=[before,start_error or dict(before,busy=1),final or self.result()]
        fixed=[progress or dict(busy=1,stage=6,dirty=1,writes=74,port_sends=4),cleanup or dict(phase=5,error=0,ticks=0)]
        with patch.object(host,'dsp_snapshot',side_effect=ds) as dsp,patch.object(host,'hf_snapshot',return_value=hf) as h,patch.object(host,'fixed',side_effect=fixed),patch.object(host,'route_snapshot',return_value=dict.fromkeys(('phase','error','native_status','busy','held','touched'),0)):
            value=host.run(Mock(),3,[],sleep=lambda _:None)
        return value,dsp,h
    def test_verified_active_cancellation(self):
        value,dsp,h=self.invoke()
        self.assertTrue(value['ordered_stop_verified']);self.assertFalse(value['duplex_audio_verified'])
        self.assertEqual([x.args[2] for x in dsp.call_args_list],[19,18,19])
        self.assertEqual([x.args[2] if len(x.args)>2 else 0 for x in h.call_args_list],[2,0,16])
    def test_ambiguous_start_does_not_allow_independent_AUC_close(self):
        with self.assertRaises(host.MonitorFailure) as e:self.invoke(start_error=TimeoutError('lost reply'))
        self.assertTrue(e.exception.program_unconfirmed)
    def test_missing_active_stage_is_not_cancellation_success(self):
        with self.assertRaises(host.MonitorFailure) as e:self.invoke(progress=dict(busy=0,stage=12,dirty=0,writes=149,port_sends=12))
        self.assertTrue(e.exception.program_unconfirmed)
    def test_pinned_coordinator_does_not_allow_independent_close(self):
        with self.assertRaises(host.MonitorFailure) as e:self.invoke(cleanup=dict(phase=6,error=3,ticks=0))
        self.assertTrue(e.exception.program_unconfirmed)
    def test_missing_DSP_restoration_cannot_pass(self):
        s=self.result();s['samples'][2]^=1
        with self.assertRaises(host.MonitorFailure):self.invoke(final=s)
    def test_completed_natural_window_is_not_active_cancel_proof(self):
        s=self.result();s['outcome']=1;s['cancel']=0
        self.assertFalse(host.validate_final(s))
    def test_native_callback_and_counter_provenance(self):
        for key,value in (('active',1),('error',1),('callback_pointer',0),('callback_pid',0),('auc_calls',2),('slot_config8',0),('codec_capture_seen',False)):
            s=self.result();s[key]=value;self.assertFalse(host.validate_final(s),key)
        for index,value in ((1,11),(4,0),(6,8193),(7,149)):
            s=self.result();s['samples'][index]=value;self.assertFalse(host.validate_final(s),index)
if __name__=='__main__':unittest.main()
