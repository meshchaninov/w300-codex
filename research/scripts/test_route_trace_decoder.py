import struct,unittest
from auc_dispatch_capsule_host import snapshot

class Phone:
 def __init__(self,tag=197):
  self.tag=tag;self.last_sequence=7
  v=[0]*32;v[29]=0x1234fedc;v[30]=0x56103000;v[31]=0xdc301010
  self.raw=struct.pack('<32I',*v);self.requests=[]
 def state(self):return dict(sid=1,open=1,mode=2,tag=self.tag)
 def request(self,*args):self.requests.append(args);return len(self.raw)
 def command(self,*args):return '+ERAM:D,'+self.raw.hex()

class Tests(unittest.TestCase):
 def test_real_reply_shape_of_all_codec_window_launchers(self):
  for tag in (196,197):
   p=Phone(tag);r=snapshot(p,1,19,expected_tag=tag)
   self.assertEqual(r['trace_samples_hex'],'1234fedc')
   self.assertEqual((r['bt_rx_sample'],r['local_rx_sample']),(0x1234,0xfedc))
   self.assertEqual(r['codec_partial_hex'],'105630dc')
   self.assertNotIn('0xc5',r['codec_registers'])
   self.assertEqual(r['slot_config7'],0x3000);self.assertEqual(r['slot_config8'],0x1010)
   self.assertTrue(r['codec_capture_seen']);self.assertEqual(r['codec_registers']['0xcc'],0x56)
   self.assertEqual(p.requests[0][3],19<<8)
 def test_wrong_session_rejected_before_request(self):
  p=Phone(194)
  with self.assertRaisesRegex(RuntimeError,'screen changed'):snapshot(p,1,19,expected_tag=197)
  self.assertFalse(p.requests)
 def test_short_reply_not_accepted(self):
  p=Phone();p.raw=p.raw[:116]
  with self.assertRaisesRegex(RuntimeError,'Bad observer'):snapshot(p,1,19,expected_tag=197)

if __name__=='__main__':unittest.main()
