"""p18 executes actual ARM rollback with cancellable 100ms active waits."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0
from test_dsp_pcm_mic_input_worker import Machine as BaseMachine,Tests as BaseTests,HEAP
from build_dsp_pcm_mic_cancel_worker import build,OUT
from build_ram_loader import symbols,sha
class Machine(BaseMachine):
    key=b'codex_dsp_p18\0';active_ms=100
    def __init__(self,*a):
        self.active_waits=0;self.cancel_at_wait=None
        super().__init__(*a)
    def hook(self,u,address,size,data):
        if address==0x44ca5df8 and u.reg_read(UC_ARM_REG_R0)==100:
            self.active_waits+=1;self.ports[0x401a]=list(range(1,9))
            if self.cancel_at_wait==self.active_waits:u.mem_write(HEAP+24,struct.pack('<I',1))
        return super().hook(u,address,size,data)
class Tests(BaseTests):
    machine_type=Machine
    @classmethod
    def setUpClass(cls):
        build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
    def test_only_active_measurement_wait_is_extended(self):
        self.begin();v=self.finish();self.assertEqual(v[0],0)
        self.assertEqual(self.m.timed_waits,[40]+[100]*50+[40])
    def test_full_config_and_program_restoration(self):
        self.begin();v=self.finish();m=self.m
        self.assertEqual(v[:6],(0,12,0x68b5b0d8,3,0x10001,0))
        self.assertEqual(v[7],(12<<16)|149);self.assertTrue(m.code_matches())
        batch=[(0x4017,i) for i in range(1,9)]+[(0x4016,i) for i in range(100,108)]
        self.assertEqual(m.io_writes,[(0x4007,0x3000),(0x4008,0x1010)]+batch*50+[(0x4007,0),(0x4008,0)]+[(0x4017,0)]*8)
    def test_executable_helper_is_never_masked_as_scratch(self):
        # Inject after the only modeled active slice, then read back. A second
        # modeled execution of deliberately corrupted code would be invalid.
        for address in (0xe2,0xe4):
            self.setUp();self.begin();self.m.cancel_at_wait=1
            self.m.corrupt_runtime_helper=address;v=self.finish()
            self.assertEqual(v[0],4);self.assertEqual(len(self.m.program_writes),74)
            self.assertEqual(len(self.m.port_packets),6)
            self.assertTrue(self.m.word(HEAP+16+260))
    def test_cancel_during_active_wait_shortens_only_active_phase(self):
        for wait in (1,3,49):
            self.setUp();self.begin();self.m.cancel_at_wait=wait;v=self.finish();m=self.m
            self.assertEqual(m.active_waits,wait)
            self.assertEqual(m.timed_waits,[40]+[100]*wait+[40])
            self.assertEqual(v[:5],(0,12,0x68b5b0d8,3,0x10001))
            self.assertEqual(v[7],(12<<16)|149);self.assertTrue(m.code_matches())
            self.assertEqual(m.state()[4],3);self.assertEqual(m.state()[6],0)
            self.assertFalse(m.word(HEAP+16+260))
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
