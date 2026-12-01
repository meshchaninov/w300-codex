"""Countdown never starts audio or bypasses ordered teardown."""
import json,unittest
from unittest.mock import patch
import test_bt_hf_ordered_stop as ordered
from test_bt_hf_call_guard import Tests as BaseTests,Machine as BaseMachine
from build_bt_hf_call_repeat import build,OUT
from build_ram_loader import sha
from test_bt_hf_route_mic_long import DSP,P
class Machine(BaseMachine):key=b'codex_dsp_p20\0'
class Tests(BaseTests):
    machine_type=Machine;build_factory=staticmethod(build);build_dir=OUT
    @classmethod
    def setUpClass(cls):
        with patch.object(ordered,'OUT',OUT):ordered.Tests.setUpClass.__func__(cls)
    def test_countdown_no_audio_and_stop_still_works(self):
        self.fixture();m=self.m
        for command in (67,68,69):
            self.assertEqual(m.command(command),0)
            self.assertEqual(m.visible[-1],f'Get ready: {70-command}')
            self.tick()
            self.assertEqual(m.visible[-1],f'Get ready: {70-command}')
        self.assertNotIn('PROBE',m.dsp_calls)
        self.assertNotIn('PROBE',m.pcm_calls)
        m.event(3)
        self.assertEqual(m.command(67),-1)
    def test_countdown_refuses_active_worker(self):
        self.fixture();self.dsp('active',1)
        self.assertEqual(self.m.command(67),-1)
    def test_route_admission_refusal_with_no_owned_fields_can_close(self):
        self.fixture();m=self.m;m.route_snapshot[2]=1
        m.event(3);self.tick();self.tick();self.tick()
        self.assertEqual(self.diag()[0],5)
    def test_route_refusal_with_any_uncertainty_stays_pinned(self):
        for index in (0,3,6,8,23):
            self.setUp();self.fixture();m=self.m
            m.route_snapshot[2]=1;m.route_snapshot[index]=1
            m.event(3);self.tick()
            self.assertEqual(self.diag()[:2],(6,4))
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
        hardware_executed=False,DSP_and_route_completions_mocked=True,
        launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
