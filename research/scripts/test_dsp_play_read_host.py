"""A retained previous sample must never be reported as a fresh DSP read."""
import unittest
from dsp_play_read_host import decode_result
class Tests(unittest.TestCase):
 def setUp(self):
  self.row=[3,1250,0,65]+[0]*26
  for index,value in ((4,1),(15,1),(19,0x12345678),(21,0x5dfb5dfb),(24,0x448fc949)):
   self.row[4+index]=value
 def test_success(self):
  r=decode_result(self.row);self.assertTrue(r['fresh_sample_valid']);self.assertEqual(r['data'],0x12345678)
 def test_refusal_keeps_old_sample_invalid(self):
  self.row[0]=4;self.row[2]=5;self.row[6]=1;self.row[8]=0
  r=decode_result(self.row);self.assertFalse(r['fresh_sample_valid']);self.assertIsNone(r['data']);self.assertIsNone(r['gate_after'])
 def test_pending_or_cancelled_is_not_fresh(self):
  for index,value in ((0,1),(4,3),(6,1),(8,1),(9,2),(15,0),(24,0)):
   with self.subTest(index=index):
    row=list(self.row);row[4+index]=value
    self.assertFalse(decode_result(row)['fresh_sample_valid'])
if __name__=='__main__':unittest.main()
