import unittest
from dsp_record_read_host import decode_sample,TARGETS
class Tests(unittest.TestCase):
 def good(self):
  s=[0]*26
  for i,v in ((1,0x43590002),(4,1),(11,1),(14,9876),(15,1),(19,0x4eff0602),(21,0x5dfb5dfb),(23,128),(24,0x448fc949),(25,9876)):s[i]=v
  return [1,128,123,99]+s
 def test_valid_read(self):
  r=decode_sample(self.good(),1);self.assertEqual(r['data'],0x4eff0602);self.assertTrue(r['callback_restored'])
 def test_wrong_identity_read_or_callback_never_valid(self):
  for index,value in ((0,2),(1,1),(4,1),(6,1),(8,3),(10,1),(12,1),(13,1),(15,2),(18,0),(19,0),(20,3),(25,0x5dff5dfb),(27,0),(28,0)):
   with self.subTest(index=index):
    r=self.good();r[index]=value
    with self.assertRaises(RuntimeError):decode_sample(r,1)
if __name__=='__main__':unittest.main()
