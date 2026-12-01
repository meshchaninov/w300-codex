"""Run all p14 ownership/rollback cases against the two-second p15 worker."""
import json,unittest
from test_dsp_pcm_mic_long_worker import Machine as BaseMachine, Tests as BaseTests
from build_dsp_pcm_mic_audible_worker import build,OUT
from build_ram_loader import symbols,sha
class Machine(BaseMachine):
 key=b'codex_dsp_p15\0'
 active_ms=2000
class Tests(BaseTests):
 machine_type=Machine
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
  hardware_executed=False,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
