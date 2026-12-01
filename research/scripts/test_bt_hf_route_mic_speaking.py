"""p17 descriptor/key with the complete route2/HFP/DSP attachment test suite."""
import json,unittest
from test_bt_hf_route_pcm_line import Machine as BaseMachine,Tests as BaseTests
from build_bt_hf_route_mic_speaking import build,OUT
from build_ram_loader import sha
from test_bt_hf_route_mic_long import DSP,P
class Machine(BaseMachine):
    key=b'codex_dsp_p17\0'
    def hook(self,u,address,size,data):
        super().hook(u,address,size,data)
        if self.dsp_env:u.mem_write(DSP+16+4,P(int(self.dsp_busy)))
class Tests(BaseTests):
    machine_type=Machine
    build_factory=staticmethod(build)
    build_dir=OUT
    def test_speech_cue_persists_until_worker_finishes(self):
        self.launch();self.ready();m=self.m;m.install_dsp()
        self.assertEqual(m.command(18),0)
        self.assertEqual(m.visible[-1],'Speak now (5 sec)')
        for _ in range(4):
            m.event(2);self.assertEqual(m.visible[-1],'Speak now (5 sec)')
        m.dsp_busy=False;m.u.mem_write(DSP+16+4,P(0))
        for _ in range(3):
            m.event(2);self.assertEqual(m.visible[-1],'Audio probe finished')
    def test_failed_start_has_no_speech_cue(self):
        self.launch();m=self.m
        self.assertEqual(m.command(18),-1);m.event(2)
        self.assertNotIn('Speak now (5 sec)',m.visible)
    def test_status_request_has_no_speech_cue(self):
        self.launch();self.ready();m=self.m;m.install_dsp()
        self.assertEqual(m.command(19),0);m.event(2)
        self.assertNotIn('Speak now (5 sec)',m.visible)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,route_and_DSP_API_mocked=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
