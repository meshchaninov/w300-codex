import json,struct,unittest
from unittest.mock import patch
import test_bt_hf_ordered_stop as ordered
from test_bt_hf_call_probe import Tests as BaseTests,Machine
from test_bt_hf_capsule import MESSAGE
from build_bt_hf_call_guard import build,OUT
from build_ram_loader import sha
class Tests(BaseTests):
    machine_type=Machine;build_factory=staticmethod(build);build_dir=OUT
    @classmethod
    def setUpClass(cls):
        with patch.object(ordered,'OUT',OUT):ordered.Tests.setUpClass.__func__(cls)
    def test_guard_diagnostic_reads_without_worker_operations(self):
        self.fixture();m=self.m
        self.assertEqual(m.command(66),0)
        self.assertEqual(m.word(MESSAGE+68),32)
        values=struct.unpack('<8I',m.u.mem_read(MESSAGE+72,32))
        self.assertEqual(values[6],0)
        self.assertNotIn('PROBE',m.dsp_calls);self.assertNotIn('PROBE',m.pcm_calls)
        m.event(3);self.assertEqual(m.command(66),0)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,DSP_and_route_completions_mocked=True,
      launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
