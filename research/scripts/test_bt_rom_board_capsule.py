"""Bounded board-table reader; inherits read, cancellation and ownership checks."""
import json
import unittest
from test_bt_rom_clock_capsule import Tests as ClockTests, Machine as ClockMachine
from build_bt_rom_capsule import build
from build_ram_loader import ROOT, symbols, sha

OUT=ROOT/'build/bt-rom-capsule-v8'

class Machine(ClockMachine):
 key=b'codex_bt_rom_8\0'

class Tests(ClockTests):
 @classmethod
 def setUpClass(cls):
  build(8);cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):
  self.m=Machine(self.blob,dict(self.names),self.wn)
  self.assertEqual(self.m.event(1),0);self.m.pump()
 def test_board_exact_window(self):
  self.begin(0x01009284);self.reply()
  self.assertEqual(self.m.state()[24],0x01009284)
  self.assertEqual(self.m.state()[3],64)
 def test_board_adjacent_rejected(self):
  for a in (0x01009280,0x01009288,0x010092c4):self.assertEqual(self.m.read(a),-1)
  self.assertFalse(self.m.sent)

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),
  'tests':result.testsRun,'hardware_executed':False,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
