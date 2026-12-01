"""Tag217 ordered stop and read-only progress, actual ARM launcher."""
import json,unittest
from unittest.mock import patch
import test_bt_hf_mic_cancel as base
import test_bt_hf_ordered_stop as ordered
from build_bt_hf_call_probe import build,OUT
from build_ram_loader import sha
class Machine(base.Machine): key=b'codex_dsp_p19\0'
class Tests(base.Tests):
    machine_type=Machine;build_factory=staticmethod(build);build_dir=OUT
    @classmethod
    def setUpClass(cls):
        with patch.object(ordered,'OUT',OUT):ordered.Tests.setUpClass.__func__(cls)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,DSP_and_route_completions_mocked=True,
      launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
