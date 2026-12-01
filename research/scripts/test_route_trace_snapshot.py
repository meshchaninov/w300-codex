import unittest
from unittest.mock import Mock,patch
import bt_hf_dsp_pcm_codec_window_snapshot as host
from test_bt_hf_dsp_pcm_codec_window_snapshot import Tests as WindowTests
class Tests(WindowTests):
 def good(self):
  v=super().good();v.pop('codec_window_hex')
  v.update(trace_samples_hex='0000fedc',bt_rx_sample=0,local_rx_sample=0xfedc,
   bt_rx_matches_sentinel=False,local_rx_matches_sentinel=False,codec_partial_hex='105630dc')
  return v
 def invoke(self,result):
  before=self.good();before['tag']=1;before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,result]+[result]*161) as read:
   return host.run(Mock(),1,[],sleep=lambda _:None,expected_tag=197),read
 def test_raw_samples_preserved_without_claiming_audio(self):
  result,read=self.invoke(self.good())
  self.assertEqual(result['bt_rx_sample'],0);self.assertEqual(result['local_rx_sample'],0xfedc)
  self.assertFalse(result['duplex_audio_verified']);self.assertNotIn('codec_window_hex',result)
  self.assertTrue(all(c.kwargs['expected_tag']==197 for c in read.call_args_list))
if __name__=='__main__':unittest.main()
