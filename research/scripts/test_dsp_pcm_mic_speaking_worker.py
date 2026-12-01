"""p17 active-window input capture plus all existing rollback/ownership tests."""
import json,struct,unittest
from test_dsp_pcm_mic_long_worker import Machine as BaseMachine,Tests as BaseTests,HEAP
from build_dsp_pcm_mic_speaking_worker import build,OUT
from build_ram_loader import symbols,sha
class Machine(BaseMachine):
    key=b'codex_dsp_p17\0'
    active_ms=5000
class Tests(BaseTests):
    machine_type=Machine
    @classmethod
    def setUpClass(cls):
        build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
    def test_codec_snapshot_captured_in_running_window(self):
        for input_active in (0,1):
            self.setUp();self.begin();m=self.m
            for offset,value in ((169,0x57),(184,0x90),(196,0x10),(205,0x56),(211,0x32)):
                m.u.mem_write(0x4c0489e9+offset,bytes([value]))
            for offset,value in ((17,1),(18,1),(19,1),(23,input_active),(26,1-input_active),(28,0)):
                m.u.mem_write(0x4c048797+offset,bytes([value]))
            original=m.apply_port
            def port(packet):
                if len(m.port_packets)==5:
                    m.u.mem_write(0x4c0489e9,bytes(768));m.u.mem_write(0x4c048797,bytes(64))
                original(packet)
            m.apply_port=port
            v=self.finish();self.assertEqual(v[0],0)
            mic,a,b=struct.unpack('<3I',m.u.mem_read(HEAP+16+264,12))
            self.assertEqual(mic,107)
            self.assertEqual(struct.pack('<I',(a>>16)|(b&0xffff0000)),bytes([0x57,0x90,0x10,0xdc|(input_active<<5)]))
            self.assertEqual(a&65535,0x3000);self.assertEqual(b&65535,0x1010)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
