import unittest
from unittest.mock import Mock,patch
import bt_hf_dsp_same_value_snapshot as host
class Tests(unittest.TestCase):
 def good(self):return dict(error=0,hook_error=0,busy=0,phase=0,outcome=1,sampled=1,active=0,
  callback_pointer=0x448fc949,pid=123,tag=2,auc_calls=1,callback_pid=99,auc_pid=99,
  samples=[0,6,0,0x08000200,0x08000200,0x5dfb5dfb,68,1])
 def run_with(self,s):
  before=self.good();before['tag']=1;before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,s]+[s]*16) as read,patch.object(host.time,'sleep'):
   result=host.run(Mock(),1,[])
   self.assertEqual([c.args[2] for c in read.call_args_list],[19,18,19])
   return result
 def test_success_requires_completed_single_write(self):
  r=self.run_with(self.good());self.assertTrue(r['hardware_write_completed']);self.assertFalse(r['routing_changed'])
 def test_bad_samples_never_accepted(self):
  for index,value in ((0,1),(1,5),(2,1),(3,0),(4,0),(5,0x5dff5dfb),(6,33),(6,8193),(7,0),(7,2)):
   s=self.good();s['samples'][index]=value
   with self.assertRaises(RuntimeError):self.run_with(s)
 def test_failed_or_stale_callback_never_accepted(self):
  for key,value in (('sampled',0),('active',1),('auc_calls',2),('callback_pid',98),('callback_pointer',0)):
   s=self.good();s[key]=value
   with self.assertRaises(RuntimeError):self.run_with(s)
 def test_prior_write_no_trigger(self):
  with patch.object(host,'snapshot',return_value=self.good()) as read:
   with self.assertRaises(RuntimeError):host.run(Mock(),1,[])
   self.assertEqual([c.args[2] for c in read.call_args_list],[19])
 def test_ambiguous_timeout_no_reissue(self):
  before=self.good();before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,TimeoutError('transport')]) as read:
   with self.assertRaises(TimeoutError):host.run(Mock(),1,[])
   self.assertEqual([c.args[2] for c in read.call_args_list],[19,18])
 def test_pending_no_reissue(self):
  s=self.good();s['busy']=1;before=self.good();before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before]+[s]*17) as read,patch.object(host.time,'sleep'):
   with self.assertRaises(TimeoutError):host.run(Mock(),1,[])
   self.assertEqual(sum(c.args[2]==18 for c in read.call_args_list),1)
if __name__=='__main__':unittest.main()
