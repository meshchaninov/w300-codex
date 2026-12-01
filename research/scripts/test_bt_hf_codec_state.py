"""Codec-cache reads plus the inherited HFP lifecycle; hardware is mocked."""
import json
import unittest
from unicorn import UC_HOOK_MEM_WRITE
from test_bt_hf_capsule import Machine, Tests as HfTests, MESSAGE
from build_bt_hf_codec_state import build, OUT, HF
from build_ram_loader import symbols, sha


class Tests(HfTests):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(HF/'worker.elf')

    def setUp(self):
        self.m=Machine(self.blob,dict(self.names),self.worker_names)

    def test_cache_pages_exact_read_only_and_no_native_requests(self):
        self.launch();m=self.m;source=bytes((i*17+i//256)&255 for i in range(768))
        m.u.mem_write(0x4c0489e9,source)
        writes=[]
        m.u.hook_add(UC_HOOK_MEM_WRITE,lambda u,a,p,s,v,d:writes.append((p,s)),
                     begin=0x4c0489e9,end=0x4c048ce8)
        sent=len(m.sent);allocs=m.heap_allocs
        data=[]
        for command in range(50,56):
            self.assertEqual(m.command(command),0)
            self.assertEqual(m.word(MESSAGE+68),128)
            data.append(bytes(m.u.mem_read(MESSAGE+72,128)))
        self.assertEqual(b''.join(data),source)
        self.assertEqual(len(m.sent),sent);self.assertEqual(m.heap_allocs,allocs)
        self.assertFalse(writes)

    def test_control_state_read_only(self):
        self.launch();m=self.m
        m.u.mem_write(0x4c048797,bytes(range(64)));m.u.mem_write(0x4c04a738,bytes(range(32)))
        before=bytes(m.u.mem_read(0x4c048000,0x3000));sent=len(m.sent)
        self.assertEqual(m.command(56),0)
        self.assertEqual(m.word(MESSAGE+68),96)
        self.assertEqual(bytes(m.u.mem_read(MESSAGE+72,96)),bytes(range(64))+bytes(range(32)))
        self.assertEqual(before,bytes(m.u.mem_read(0x4c048000,0x3000)))
        self.assertEqual(len(m.sent),sent)

    def test_cache_page_bounds_rejected(self):
        self.launch()
        for command in (18,19,49,57,255):
            self.assertEqual(self.m.command(command),-1)


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        hardware_executed=False,codec_cache_read_only=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
