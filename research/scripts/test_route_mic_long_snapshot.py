import unittest
from unittest.mock import Mock,patch
import bt_hf_dsp_pcm_codec_window_snapshot as host
from test_bt_hf_dsp_pcm_codec_window_snapshot import Tests as WindowTests
class Tests(WindowTests):
 expected_tag=201
 def good(self):
  v=super().good();v.pop('codec_window_hex')
  v.update(mic_last_sample=0xfedc,mic_last_sample_signed=-292,
   mic_matches_sentinel=False,codec_partial_hex='105630dc')
  return v
 def invoke(self,result):
  before=self.good();before['tag']=1;before['samples']=[0]*8
  with patch.object(host,'snapshot',side_effect=[before,result]+[result]*161) as read:
   return host.run(Mock(),1,[],sleep=lambda _:None,expected_tag=self.expected_tag),read
 def test_raw_samples_preserved_without_claiming_audio(self):
  result,read=self.invoke(self.good())
  self.assertEqual(result['mic_last_sample_signed'],-292);self.assertNotIn('bt_rx_sample',result)
  self.assertFalse(result['duplex_audio_verified']);self.assertNotIn('codec_window_hex',result)
  self.assertTrue(all(c.kwargs['expected_tag']==self.expected_tag for c in read.call_args_list))
class AudibleTests(Tests):
 expected_tag=205
class PCMLineTests(Tests):
 expected_tag=207
if __name__=='__main__':unittest.main()
