import struct
import unittest
from unittest.mock import Mock, patch
import bt_hf_dsp_pcm_codec_window_snapshot as host
from auc_dispatch_capsule_host import snapshot

class Tests(unittest.TestCase):
 def good(self):
  return dict(error=0,hook_error=0,busy=0,phase=0,outcome=1,sampled=1,active=0,
   callback_pointer=0x448fc949,pid=123,tag=2,auc_calls=1,callback_pid=99,auc_pid=99,
   codec_capture_seen=True,codec_window_hex="00000000000000c0",codec_registers={},codec_software_flags=192,slot_config7=0x3000,slot_config8=0x1010,
   samples=[0,12,0x68b5b0d8,3,0x10001,0x5dfb5dfb,1203,(12<<16)|149])
 def invoke(self, result):
  before=self.good();before['tag']=1;before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,result]+[result]*161) as read:
   return host.run(Mock(),1,[],sleep=lambda _:None),read
 def test_complete_success(self):
  result,read=self.invoke(self.good())
  self.assertTrue(result['crossbridge_probe_completed']);self.assertTrue(result['original_code_restored'])
  self.assertEqual(result['active_IO_4008_config'],0x1010)
  self.assertEqual([c.args[2] for c in read.call_args_list],[19,18,19])
 def test_missing_capture_refuses_success_but_allows_confirmed_cleanup(self):
  s=self.good();s['codec_capture_seen']=False
  with self.assertRaises(host.MonitorFailure) as raised:self.invoke(s)
  self.assertFalse(raised.exception.program_unconfirmed)
 def test_initial_fingerprint_refusal_allows_cleanup_without_claiming_success(self):
  s=self.good();s['samples']=[4,1,0,0,0,0x5dfb5dfb,192,0];s['codec_capture_seen']=False
  with self.assertRaises(host.MonitorFailure) as raised:self.invoke(s)
  self.assertFalse(raised.exception.program_unconfirmed)
  for i,value in ((1,2),(1,0x10001),(6,193),(7,1),(7,1<<16),(5,0x5dff5dfb)):
   bad=dict(s,samples=s['samples'].copy());bad['samples'][i]=value
   self.assertFalse(host.preflight_refused_without_mutation(bad))
  for key,value in (('busy',1),('active',1),('sampled',0),('callback_pid',98),('hook_error',1),('callback_pointer',0)):
   self.assertFalse(host.preflight_refused_without_mutation(dict(s,**{key:value})))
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
  for index,value in ((5,0x5dff5dfb),(6,1202),(6,8193),(7,32)):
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
  p=Mock();p.state.return_value=dict(sid=1,open=1,tag=190,mode=2)
  p.request.return_value=128;p.command.return_value='+ERAM:D,'+struct.pack('<32I',*range(32)).hex()
  result=snapshot(p,1,19,expected_tag=190)
  self.assertEqual([result[k] for k in ('slot_config7','slot_config8')],[30,31])
  self.assertEqual(result['samples'],list(range(16,24)))

 def test_codec_bytes_do_not_pollute_slot_verification(self):
  p=Mock();p.state.return_value=dict(sid=1,open=1,tag=190,mode=2)
  values=[0]*32;values[29:]=[0x002a1643,0x05143000,0xdf101010]
  p.request.return_value=128;p.command.return_value='+ERAM:D,'+struct.pack('<32I',*values).hex()
  result=snapshot(p,1,19,expected_tag=190)
  self.assertEqual(result['codec_window_hex'],'43162a00140510df')
  self.assertEqual(result['codec_registers'],{'0xc0':0x43,'0xc2':0x16,'0xc5':0x2a,'0xc6':0,'0xc9':0x14,'0xcc':5,'0xce':0x10})
  self.assertTrue(result['codec_capture_seen'])
  self.assertEqual(result['slot_config7'],0x3000);self.assertEqual(result['slot_config8'],0x1010)

if __name__=='__main__':unittest.main()
