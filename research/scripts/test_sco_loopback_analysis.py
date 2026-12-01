import unittest
import numpy as np
from analyze_sco_loopback import analyze,RATE
class Tests(unittest.TestCase):
 def test_short_delayed_tone_survives_phase_gain_and_noise(self):
  rng=np.random.default_rng(22);x=np.zeros(8*RATE);n=320;t=np.arange(n)/RATE
  x[17324:17324+n]=.012*np.sin(2*np.pi*523*t+1.3)+rng.normal(0,.0005,n)
  r=analyze(x);self.assertTrue(r['tone_detected']);self.assertGreater(r['matching_duration_seconds'],.025)
 def test_silence_noise_spikes_wrong_tone_not_accepted(self):
  rng=np.random.default_rng(22);spikes=np.zeros(8*RATE);spikes[::1300]=.02
  for x in (np.zeros(8*RATE),rng.normal(0,.004,8*RATE),spikes,.01*np.sin(2*np.pi*800*np.arange(8*RATE)/RATE)):
   self.assertFalse(analyze(x)['tone_detected'])
 def test_nan_and_short_rejected(self):
  self.assertFalse(analyze([0]*10)['tone_detected']);self.assertFalse(analyze([np.nan]*200)['tone_detected'])
if __name__=='__main__':unittest.main()
