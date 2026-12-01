"""Original ARM execution checks for fixed read-only clock-state windows."""
import json
import unittest
from test_bt_rom_capsule import Machine as BaseMachine, Tests as BaseTests
from build_bt_rom_capsule import build
from build_ram_loader import ROOT, symbols, sha

OUT=ROOT/'build/bt-rom-capsule-v7'

class Machine(BaseMachine):
 key=b'codex_bt_rom_7\0'

class Tests(BaseTests):
 @classmethod
 def setUpClass(cls):
  build(7);cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):
  self.m=Machine(self.blob,dict(self.names),self.wn)
  self.assertEqual(self.m.event(1),0);self.m.pump()
 def test_exact_clock_windows(self):
  import struct
  for index,address in enumerate((0x01000a20,0x01000f40,0x0100549c)):
   self.begin(address)
   self.assertEqual(self.m.sent[-1][11:16],struct.pack('<I',address)+b'\x40')
   self.m.reply(tag=0x48000080+(index<<6),payload=b'\0'+bytes(64))
   self.assertEqual(self.m.state()[24],address)
   self.assertEqual(self.m.state()[3],64)
 def test_no_adjacent_or_mmio_clock_reads(self):
  for address in (0x01000a1c,0x01000a24,0x01000f3c,0x01000f44,
                  0x01005498,0x010054a0,0x0111ae60):
   self.assertEqual(self.m.read(address),-1)
  self.assertFalse(self.m.sent)

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),
  'tests':result.testsRun,'hardware_executed':False,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
