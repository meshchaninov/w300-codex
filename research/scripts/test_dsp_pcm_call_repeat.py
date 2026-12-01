"""Execute p20 ARM lifecycle and rollback with modeled DSP peripherals."""
import json,unittest
from test_dsp_pcm_call_probe import Machine as BaseMachine,Tests as BaseTests
from build_dsp_pcm_call_repeat import build,OUT
from build_ram_loader import ROOT,symbols,sha
class Machine(BaseMachine):key=b'codex_dsp_p20\0'
class Tests(BaseTests):
    machine_type=Machine
    @classmethod
    def setUpClass(cls):
        build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
    def test_worker_code_unchanged_from_verified_p19(self):
        # Package tag and checksum differ; compare actual linked text/data.
        new=(OUT/'worker.payload').read_bytes()
        old=(ROOT/'build/dsp-pcm-call-probe-v1/worker.payload').read_bytes()
        self.assertEqual(new[:24]+new[28:],old[:24]+old[28:])
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
        hardware_executed=False,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
