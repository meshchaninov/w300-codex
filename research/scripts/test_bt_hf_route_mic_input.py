"""p16 descriptor/key with the complete route2/HFP/DSP attachment test suite."""
import json,unittest
from test_bt_hf_route_pcm_line import Machine as BaseMachine,Tests as BaseTests
from build_bt_hf_route_mic_input import build,OUT
from build_ram_loader import sha
class Machine(BaseMachine):key=b'codex_dsp_p16\0'
class Tests(BaseTests):
    machine_type=Machine
    build_factory=staticmethod(build)
    build_dir=OUT
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,route_and_DSP_API_mocked=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
