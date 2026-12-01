import unittest
from unittest.mock import Mock,patch
import bt_hf_dsp_snapshot as host
class Tests(unittest.TestCase):
 def good(self):return dict(error=0,hook_error=0,busy=0,phase=0,outcome=1,sampled=1,active=0,
   callback_pointer=0x448fc949,pid=70001,tag=2,auc_calls=1,callback_pid=99,auc_pid=99,samples=[0,0,0,0x50d590ac,2,0x5dfb5dfb,1,128])
 def sequence(self,s):
  previous=self.good();previous['tag']=1
  return [previous,s]+[s]*16
 def test_one_request_then_snapshot(self):
  p=Mock();s=self.good();log=[]
  with patch.object(host,'snapshot',side_effect=self.sequence(s)) as read,patch.object(host.time,'sleep'):
   result=host.read(p,1,log)
  self.assertEqual([c.args[2] for c in read.call_args_list],[19,18,19]);self.assertEqual(result['data'],0x50d590ac)
 def test_rejects_old_sample_when_error_or_not_sampled(self):
  for key,value in [('error',1),('hook_error',2),('sampled',0),('active',1),('callback_pointer',0),('auc_calls',0),('callback_pid',98)]:
   with self.subTest(key=key):
    s=self.good();s[key]=value
    with patch.object(host,'snapshot',side_effect=self.sequence(s)),patch.object(host.time,'sleep'):
     with self.assertRaises(RuntimeError):host.read(Mock(),1,[])
 def test_timeout_never_reissues(self):
  s=self.good();s['busy']=1
  with patch.object(host,'snapshot',side_effect=self.sequence(s)) as read,patch.object(host.time,'sleep'):
   with self.assertRaises(TimeoutError):host.read(Mock(),1,[])
  self.assertEqual(sum(c.args[2]==18 for c in read.call_args_list),1)
 def test_bad_gate_or_read_status_rejected(self):
  for index,value in ((0,3),(5,0x5dff5dfb),(7,999)):
   s=self.good();s['samples'][index]=value
   with patch.object(host,'snapshot',side_effect=self.sequence(s)),patch.object(host.time,'sleep'):
    with self.assertRaises(RuntimeError):host.read(Mock(),1,[])
 def test_stale_tag_never_accepted(self):
  s=self.good();s['tag']=1
  with patch.object(host,'snapshot',side_effect=self.sequence(s)),patch.object(host.time,'sleep'):
   with self.assertRaises(TimeoutError):host.read(Mock(),1,[])
 def test_fixed_indexes_and_invalid_request(self):
  for index,address in enumerate(host.TARGETS,1):
   s=self.good();s['samples'][7]=address
   with patch.object(host,'snapshot',side_effect=self.sequence(s)) as read,patch.object(host.time,'sleep'):
    self.assertEqual(host.read(Mock(),1,[],index)['address'],address)
   self.assertEqual(read.call_args_list[1].args[2],18 if index==1 else 18+index)
  with patch.object(host,'snapshot') as read:
   for index in (0,10,255):
    with self.assertRaises(ValueError):host.read(Mock(),1,[],index)
   read.assert_not_called()
if __name__=='__main__':unittest.main()
