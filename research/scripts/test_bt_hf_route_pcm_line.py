"""Route2 attachment ABI and C9 guard, with existing HFP cancellation tests."""
import json,unittest
from test_bt_hf_route_mic_long import Machine as BaseMachine,Tests as BaseTests,ROUTE
from build_bt_hf_route_pcm_line import build,OUT
from build_ram_loader import sha
class Machine(BaseMachine):
    key=b'codex_dsp_p15\0'
    route_key=b'codex_route_2\0'
    route_magic=0x43525432
    route_code=(ROUTE+16+240+31)&~31
    route_words=28
class Tests(BaseTests):
    machine_type=Machine
    build_factory=staticmethod(build)
    build_dir=OUT
    compile_extra=('-DCODEX_ROUTE_PCM_LINE',)
    def test_disabled_PCM_output_refuses_DSP(self):
        self.launch();self.ready();m=self.m;m.install_dsp()
        m.u.mem_write(0x4c0489e9+196,b'\x14')
        self.assertEqual(m.command(18),-1);self.assertNotIn('PROBE',m.dsp_calls)
        m.u.mem_write(0x4c0489e9+196,b'\x10')
        self.assertEqual(m.command(18),0)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,route_and_DSP_API_mocked=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
