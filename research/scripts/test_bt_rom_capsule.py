"""Bounded ROM reader: relocated native execution, no phone I/O."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_chip_capsule import Machine as ChipMachine,HEAP,STATE,CODE,PID,P
from test_bt_capsule import MESSAGE
from build_bt_rom_capsule import build,OUT
from build_ram_loader import symbols,sha
class Machine(ChipMachine):
 key=b'codex_bt_rom_6\0'
 def hook(self,u,a,size,data):
  if a in (0x44149d26,0x44149d3a):
   r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
   assert r[0]==123 and bytes(u.mem_read(r[1],16)).startswith(self.key)
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def read(self,address):
  self.u.mem_write(MESSAGE,P(5)+b'\1'+P(address)+bytes(195));return self.event(4,MESSAGE)
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):
  self.m=Machine(self.blob,dict(self.names),self.wn);self.assertEqual(self.m.event(1),0);self.m.pump()
 def begin(self,address=0x8000):self.assertEqual(self.m.read(address),0);self.m.pump()
 def reply(self,**kw):self.m.reply(tag=0x48000080,payload=b'\0'+bytes(range(64)),**kw)
 def test_exact_fd10_block_one_request(self):
  self.begin();m=self.m;self.assertEqual(len(m.sent),1);r=m.sent[0]
  self.assertEqual(r[8:16],struct.pack('<HB',0x110,63)+P(0x8000)+b'\x40');self.assertEqual(r[263],5)
  self.reply();self.assertEqual(m.state()[:5],(0,0x48000080,0,64,1));self.assertEqual(m.state()[25],65<<8)
  self.assertEqual(struct.pack('<16I',*m.state()[8:24]),bytes(range(64)));self.assertFalse(m.allocations)
 def test_fixed_ram_table_allowlist_full_address(self):
  self.begin(0x010004d8);self.assertEqual(self.m.sent[0][11:16],P(0x010004d8)+b'\x40');self.reply()
 def test_fixed_pcm_ram_windows(self):
  for index,a in enumerate((0x01001040,0x01001080,0x0100516c)):
   self.begin(a);self.assertEqual(self.m.sent[-1][11:16],P(a)+b'\x40')
   self.m.reply(tag=0x48000080+(index<<6),payload=b'\0'+bytes(64))
   self.assertEqual(self.m.state()[24],a);self.assertEqual(self.m.state()[3],64)
 def test_no_arbitrary_pcm_ram_ranges(self):
  for a in (0x0100103c,0x01001044,0x01001084,0x01005168,0x01005170):self.assertEqual(self.m.read(a),-1)
  self.assertFalse(self.m.sent)
 def test_reject_mmio_other_ram_and_bound_crossing(self):
  for a in (1,0x47fc0,0x48000,0x01000000,0x010004d4,0x010005f4,0x01114014,0xffffffff):self.assertEqual(self.m.read(a),-1)
  self.assertFalse(self.m.sent)
 def test_last_rom_block(self):self.begin(0x47fbc);self.reply();self.assertEqual(self.m.state()[24],0x47fbc)
 def test_busy_cannot_change_target(self):
  self.begin();self.assertEqual(self.m.read(0),-1);self.reply();self.assertEqual(self.m.state()[24],0x8000)
 def test_cancel_and_erased_module_drains(self):
  self.begin();self.m.event(3);self.m.u.mem_write(CODE,bytes(65536));self.m.pump();self.reply()
  self.assertEqual(self.m.state()[4],3);self.assertEqual(len(self.m.sent),1);self.assertFalse(self.m.allocations)
 def test_cancel_before_submit(self):self.m.read(0);self.m.event(3);self.m.pump();self.assertFalse(self.m.sent)
 def test_short_reply_error_no_data_no_retry(self):
  self.begin();self.reply(length=5);self.assertEqual(self.m.state()[2],255);self.assertEqual(self.m.state()[3],0);self.assertEqual(len(self.m.sent),1)
 def test_controller_error(self):
  self.begin();self.m.reply(tag=0x48000080,payload=b'\x12');self.assertEqual(self.m.state()[2],18)
 def test_transport_error_separate_diagnostic(self):
  self.begin();self.m.reply(tag=0x48000080,status=3,payload=b'\x81')
  self.assertEqual(self.m.state()[25],0x810103);self.assertEqual(self.m.state()[3],0)
 def test_foreign_or_stale_ignored(self):
  self.begin();self.reply(source=0x999);self.m.reply(tag=0x48000081);self.assertEqual(self.m.state()[5],2);self.reply()
 def test_new_generation_cannot_use_prior_response(self):
  self.begin();self.reply();self.m.read(0);self.m.pump();self.reply();self.assertEqual(self.m.state()[5],1)
  self.m.reply(tag=0x480000c0,payload=b'\0'+bytes(64));self.assertEqual(self.m.state()[0],0)
 def test_reopen_reuses_worker(self):
  self.begin();self.reply();self.m.event(3);self.m.u.mem_write(STATE,bytes(108));self.m.event(1);self.m.pump()
  self.assertEqual(self.m.create_count,1);self.assertEqual(self.m.heap_allocs,1)
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
