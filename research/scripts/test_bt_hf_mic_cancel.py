"""p18 launcher ordered shutdown and read-only active-stage visibility."""
import json,struct,unittest
from unittest.mock import patch
import test_bt_hf_ordered_stop as base
from test_bt_hf_route_mic_long import DSP,P
from test_bt_hf_capsule import MESSAGE
from build_bt_hf_mic_cancel import build,OUT
from build_ram_loader import sha
class Machine(base.Machine):key=b'codex_dsp_p18\0'
class Tests(base.Tests):
    machine_type=Machine;build_factory=staticmethod(build);build_dir=OUT
    @classmethod
    def setUpClass(cls):
        with patch.object(base,'OUT',OUT):super().setUpClass()
    def test_progress_is_readonly_and_available_during_stop(self):
        self.fixture();m=self.m;m.dsp_busy=True
        self.dsp('monitor_dirty',1);self.dsp('monitor_writes',74);self.dsp('port.sends',4)
        m.u.mem_write(DSP+16+self.dsp_offsets['sample']+4,P(6))
        self.assertEqual(m.command(65),0)
        self.assertEqual(m.word(MESSAGE+68),32)
        self.assertEqual(struct.unpack('<8I',m.u.mem_read(MESSAGE+72,32))[:6],(1,0,6,1,74,4))
        self.assertNotIn('PROBE',m.dsp_calls)
        m.event(3);self.assertEqual(m.command(65),0)
        self.assertEqual(m.command(19),0);self.assertEqual(m.command(60),0)
        self.assertNotIn('PROBE',m.dsp_calls);self.assertNotIn('PROBE',m.pcm_calls)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,DSP_and_route_completions_mocked=True,
      launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
