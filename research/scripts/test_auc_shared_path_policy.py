"""Offline ARM checks for the narrow coexistence classifier.

No upload package is saved and no existing conversation bundle is rebuilt.
The conversation owner separately verifies stable snapshots, route and duration.
"""
import json
import struct
import unittest
from test_bt_native import ROOT, FLAGS, run, package, symbols, NativeMachine, DATA, P

OUT=ROOT/'build/auc-shared-path-policy'
TABLE,SLOTS,PATH=DATA+0x100,DATA+0x300,DATA+0x400
PID,TAG=65823,0x70000002

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUT.mkdir(exist_ok=True)
        (OUT/'test.c').write_text('#include "auc_shared_path.h"\nint check(const u8*t,const u8*s,u32 p,const AudioPath*a){return auc_shared_path(t,s,p,a);}\n')
        run('arm-none-eabi-gcc',*FLAGS,'-I',str(ROOT/'native/ram'),'-c',str(OUT/'test.c'),'-o',str(OUT/'test.o'))
        elf=OUT/'test.elf'
        run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','check','-o',str(elf),str(OUT/'test.o'))
        cls.blob,_=package(elf,232,0);cls.names=symbols(elf)
    def setUp(self):
        self.m=NativeMachine(self.blob,self.names)
        self.own=bytes.fromhex('01200000ff00ff0000000000020000701f010100')
        self.stock=bytes.fromhex('01210001ff00ff000000000015c20000e2000100')
        self.table=self.own+self.stock+bytes(160)
        self.slots=bytearray(64);self.slots[2:11]=bytes([1,0,0,255,255,255,2,1,1]);self.slots[16]=1
        self.path=struct.pack('<4I',2,TAG,0,0)+self.own[1:7]+bytes(2)
    def check(self,table=None,slots=None,path=None,pid=PID):
        self.m.u.mem_write(TABLE,self.table if table is None else bytes(table))
        self.m.u.mem_write(SLOTS,bytes(self.slots) if slots is None else bytes(slots))
        self.m.u.mem_write(PATH,self.path if path is None else bytes(path))
        return self.m.call('check',TABLE,SLOTS,pid,PATH)
    def test_exact_observed_path_pair_and_reordered_rows(self):
        self.assertEqual(self.check(),1)
        self.assertEqual(self.check(table=bytes(100)+self.stock+self.own+bytes(60)),1)
        slots=self.slots.copy();slots[2]=2
        self.assertEqual(self.check(slots=slots),1)
    def test_unknown_client_generation_tag_source_sink_and_duplicate_rejected(self):
        for offset,value in ((16,PID+1),(12,TAG+1),(36,65762+0x10000)):
            with self.subTest(offset=offset):
                table=bytearray(self.table);table[offset:offset+4]=P(value)
                self.assertEqual(self.check(table=table),0)
        for offset,value in ((0,2),(20,2),(22,1),(23,0),(23,2),(24,0),(25,1),(26,0),(27,1),(28,1),(21,32)):
            with self.subTest(offset=offset,value=value):
                table=bytearray(self.table);table[offset]=value
                self.assertEqual(self.check(table=table),0)
        self.assertEqual(self.check(table=self.own+self.stock+self.stock+bytes(140)),0)
        self.assertEqual(self.check(table=self.own+bytes(180)),0)
        self.assertEqual(self.check(table=self.stock+bytes(180)),0)
    def test_physical_route_changes_rejected(self):
        for index in (3,4,5,6,7,9,10,16):
            with self.subTest(index=index):
                slots=self.slots.copy();slots[index]^=1
                self.assertEqual(self.check(slots=slots),0)
        for route in (0,3,4,255):
            slots=self.slots.copy();slots[2]=route
            self.assertEqual(self.check(slots=slots),0)
    def test_unowned_or_closing_handle_rejected(self):
        self.assertEqual(self.check(pid=0),0)
        for offset,value in ((0,3),(8,1),(12,1),(16,0),(17,1),(18,1),(19,0),(20,1),(21,0)):
            with self.subTest(offset=offset):
                path=bytearray(self.path);path[offset]=value
                self.assertEqual(self.check(path=path),0)

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
        hardware_access=False,integrated_in_conversation=True,
        limitation='Pure snapshot classification only; concurrent snapshot stability and bounded coexistence remain caller responsibilities.'),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
