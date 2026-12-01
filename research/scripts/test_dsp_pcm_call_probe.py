"""Actual ARM worker: full 15-second lease, early stop and bounded rollback."""
import json,unittest
from test_dsp_pcm_mic_cancel_worker import Machine as BaseMachine,Tests as BaseTests
from build_dsp_pcm_call_probe import build,OUT
from build_ram_loader import symbols,sha
class Machine(BaseMachine): key=b'codex_dsp_p19\0'
class Tests(BaseTests):
    machine_type=Machine
    @classmethod
    def setUpClass(cls):
        build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
    def test_only_active_measurement_wait_is_extended(self):
        self.begin();v=self.finish();self.assertEqual(v[0],0)
        self.assertEqual(self.m.timed_waits,[40]+[100]*150+[40])
    def test_full_config_and_program_restoration(self):
        self.begin();v=self.finish();m=self.m
        self.assertEqual(v[:6],(0,12,0x68b5b0d8,3,0x10001,0))
        self.assertEqual(v[7],(12<<16)|149);self.assertTrue(m.code_matches())
        batch=[(0x4017,i) for i in range(1,9)]+[(0x4016,i) for i in range(100,108)]
        self.assertEqual(m.io_writes,[(0x4007,0x3000),(0x4008,0x1010)]+batch*150+[(0x4007,0),(0x4008,0)]+[(0x4017,0)]*8)
    def test_late_stop_at_fourteenth_second_restores(self):
        self.begin();self.m.cancel_at_wait=140;v=self.finish()
        self.assertEqual(self.m.active_waits,140)
        self.assertEqual(v[:5],(0,12,0x68b5b0d8,3,0x10001))
        self.assertTrue(self.m.code_matches());self.assertEqual(self.m.state()[4],3)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
