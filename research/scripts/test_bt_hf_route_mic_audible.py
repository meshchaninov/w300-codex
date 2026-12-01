"""All HFP/route/worker-identity checks for new p15 launcher."""
import json,unittest
from test_bt_hf_route_mic_long import Machine as BaseMachine, Tests as BaseTests
from build_bt_hf_route_mic_audible import build,OUT
from build_ram_loader import sha
class Machine(BaseMachine):key=b'codex_dsp_p15\0'
class Tests(BaseTests):
 machine_type=Machine
 build_factory=staticmethod(build)
 build_dir=OUT
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
  hardware_executed=False,route_and_DSP_API_mocked=True,
  launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
