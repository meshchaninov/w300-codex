import struct
import unittest
from unittest.mock import Mock, patch
import bt_hf_dsp_pcm_rolling_snapshot as host
from auc_dispatch_capsule_host import snapshot

class Tests(unittest.TestCase):
 def good(self):
  return dict(error=0,hook_error=0,busy=0,phase=0,outcome=1,sampled=1,active=0,
   callback_pointer=0x448fc949,pid=123,tag=2,auc_calls=1,callback_pid=99,auc_pid=99,
   rx_samples01=0x00010002,rx_samples23=0x8000ffff,rx_capture_state=0x00200001,
   samples=[0,12,0x68b5b0d8,3,0x10001,0x5dfb5dfb,1167,(12<<16)|111])
 def invoke(self, result):
  before=self.good();before['tag']=1;before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,result]+[result]*161) as read:
   return host.run(Mock(),1,[],sleep=lambda _:None),read
 def test_complete_success(self):
  result,read=self.invoke(self.good())
  self.assertTrue(result['RX_capture_probe_completed']);self.assertTrue(result['original_code_restored'])
  self.assertEqual(result['BT_RX_samples_u16'],[1,2,0x8000,0xffff]);self.assertTrue(result['samples_captured']);self.assertEqual(result['RX_samples_drained'],128)
  self.assertEqual([c.args[2] for c in read.call_args_list],[19,18,19])
 def test_no_data_still_confirms_rollback(self):
  s=self.good();s['rx_capture_state']=1
  result,_=self.invoke(s)
  self.assertFalse(result['samples_captured']);self.assertTrue(result['original_code_restored'])
 def test_incomplete_rollback_is_unconfirmed(self):
  for index,value in ((1,9),(2,0),(4,0)):
   s=self.good();s['samples'][index]=value
   with self.assertRaises(host.MonitorFailure) as raised:self.invoke(s)
   self.assertTrue(raised.exception.program_unconfirmed)
 def test_execution_marker_missing_is_not_success(self):
  s=self.good();s['samples'][0]=13;s['samples'][3]=0
  with self.assertRaises(host.MonitorFailure) as raised:self.invoke(s)
  self.assertFalse(raised.exception.program_unconfirmed)
 def test_provenance_and_counts(self):
  for key,value in (('sampled',0),('active',1),('auc_calls',2),('callback_pid',98),('callback_pointer',0)):
   s=self.good();s[key]=value
   with self.assertRaises(host.MonitorFailure):self.invoke(s)
  for index,value in ((5,0x5dff5dfb),(6,1166),(6,8193),(7,32)):
   s=self.good();s['samples'][index]=value
   with self.assertRaises(host.MonitorFailure):self.invoke(s)
 def test_prior_use_does_not_trigger(self):
  with patch.object(host,'snapshot',return_value=self.good()) as read:
   with self.assertRaises(host.MonitorFailure):host.run(Mock(),1,[],sleep=lambda _:None)
   self.assertEqual([c.args[2] for c in read.call_args_list],[19])
 def test_transport_failure_no_retry(self):
  before=self.good();before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,TimeoutError('lost')]) as read:
   with self.assertRaises(host.MonitorFailure) as raised:host.run(Mock(),1,[],sleep=lambda _:None)
   self.assertTrue(raised.exception.program_unconfirmed)
   self.assertEqual([c.args[2] for c in read.call_args_list],[19,18])
 def test_pending_single_trigger(self):
  s=self.good();s['busy']=1
  with self.assertRaises(host.MonitorFailure):self.invoke(s)
 def test_extended_wire_layout(self):
  p=Mock();p.state.return_value=dict(sid=1,open=1,tag=179,mode=2)
  p.request.return_value=128;p.command.return_value='+ERAM:D,'+struct.pack('<32I',*range(32)).hex()
  result=snapshot(p,1,19,expected_tag=179)
  self.assertEqual([result[k] for k in ('rx_samples01','rx_samples23','rx_capture_state')],[29,30,31])
  self.assertEqual(result['samples'],list(range(16,24)))

if __name__=='__main__':unittest.main()
