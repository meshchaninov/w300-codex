import struct,unittest
from unittest.mock import Mock,patch
import bt_hf_dsp_block_snapshot as host
class Tests(unittest.TestCase):
 def good(self):return dict(error=0,hook_error=0,busy=0,phase=0,outcome=1,sampled=1,active=0,
   callback_pointer=0x448fc949,pid=123,tag=2,auc_calls=1,callback_pid=99,auc_pid=99,
   samples=[0,0,0,192,2,0x5dfb5dfb,192,1])
 def sequence(self,s):
  previous=self.good();previous['tag']=1
  return [previous,s]+[s]*16
 def capture(self,s):
  with patch.object(host,'snapshot',side_effect=self.sequence(s)),patch.object(host.time,'sleep'):
   return host.capture(Mock(),1,1,[])
 def test_one_trigger_and_fresh_complete_capture(self):
  s=self.good()
  with patch.object(host,'snapshot',side_effect=self.sequence(s)) as read,patch.object(host.time,'sleep'):
   m=host.capture(Mock(),1,1,[])
  self.assertEqual([c.args[2] for c in read.call_args_list],[19,18,19]);self.assertEqual(m['pairs'],192)
 def test_partial_failed_busy_or_wrong_region_is_not_complete(self):
  for index,value in ((0,3),(2,2),(3,191),(5,0x5dff5dfb),(6,0),(6,8193),(7,2)):
   s=self.good();s['samples'][index]=value
   with self.assertRaises(RuntimeError):self.capture(s)
  for key,value in (('sampled',0),('active',1),('auc_calls',2),('callback_pid',98),('callback_pointer',0)):
   s=self.good();s[key]=value
   with self.assertRaises(RuntimeError):self.capture(s)
 def test_stale_generation_or_timeout_never_reissues(self):
  for key,value in (('tag',1),('busy',1)):
   s=self.good();s[key]=value
   with patch.object(host,'snapshot',side_effect=self.sequence(s)) as read,patch.object(host.time,'sleep'):
    with self.assertRaises(TimeoutError):host.capture(Mock(),1,1,[])
   self.assertEqual(sum(c.args[2]==18 for c in read.call_args_list),1)
 def test_chunk_byte_order_and_bounds(self):
  m=self.capture(self.good());values=[2,1,0,192,24,128,0x5dfb5dfb,123]+[0x12345678]*24
  raw=struct.pack('<32I',*values)
  self.assertEqual(host.decode_chunk(raw,m,0),bytes.fromhex('34127856')*24)
  for i in range(8):
   bad=list(values);bad[i]+=1
   with self.assertRaises(RuntimeError):host.decode_chunk(struct.pack('<32I',*bad),m,0)
  for bad in (raw[:28],raw[:-4],raw+b'\0'*4):
   with self.assertRaises(RuntimeError):host.decode_chunk(bad,m,0)
 def test_short_final_chunk(self):
  m=dict(generation_tag=2,index=2,start_word=0x2e2c,pairs=16,gate_before=0x5dfb,gate_after=0x5dfb,worker_pid=123)
  raw=struct.pack('<24I',2,2,0,16,16,0x2e2c,0x5dfb5dfb,123,*([0]*16))
  self.assertEqual(host.decode_chunk(raw,m,0),bytes(64))
 def test_screen_change_rejects_download_before_RPC(self):
  p=Mock();p.state.return_value={'sid':1,'open':1,'tag':158,'mode':2}
  with patch.object(host,'rpc') as rpc:
   with self.assertRaises(RuntimeError):host.download(p,1,self.capture(self.good()))
   rpc.assert_not_called()
if __name__=='__main__':unittest.main()
