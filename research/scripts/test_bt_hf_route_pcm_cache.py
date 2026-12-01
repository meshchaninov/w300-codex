"""Route2 full-cache launcher; DSP commands must remain unavailable."""
import json,unittest
from test_bt_hf_route_fields import Machine as BaseMachine,Tests as BaseTests,PCM
from build_bt_hf_route_pcm_cache import build,OUT
from build_ram_loader import sha
from test_bt_hf_capsule import MESSAGE
class Machine(BaseMachine):
    route_key=b'codex_route_2\0'
    route_magic=0x43525432
    route_code=(PCM+16+240+31)&~31
    route_words=28
class Tests(BaseTests):
    machine_type=Machine
    build_factory=staticmethod(build)
    build_dir=OUT
    def test_fixed_codec_pages_and_state(self):
        self.launch();m=self.m
        for cmd in range(50,57):
            size=96 if cmd==56 else 128
            raw=bytes((i+cmd)%256 for i in range(size))
            if cmd==56:
                m.u.mem_write(0x4c048797,raw[:64]);m.u.mem_write(0x4c04a738,raw[64:])
            else:m.u.mem_write(0x4c0489e9+(cmd-50)*128,raw)
            self.assertEqual(m.command(cmd),0);self.assertEqual(m.word(MESSAGE+68),size)
            self.assertEqual(bytes(m.u.mem_read(MESSAGE+72,size)),raw)
    def test_no_DSP_bridge(self):
        self.launch();m=self.m
        for cmd in (18,19,20):self.assertEqual(m.command(cmd),-1)
if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
      hardware_executed=False,route_worker_API_mocked=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
