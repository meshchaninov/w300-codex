"""Execute fixed read-only PCM configuration reads; no phone IO."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_chip_capsule import Machine as ChipMachine,HEAP,STATE,CODE,PID,P
from build_bt_pcm_regs_capsule import build,OUT
from build_ram_loader import symbols,sha
class Machine(ChipMachine):
 def hook(self,u,a,size,data):
  if a in (0x44149d26,0x44149d3a):
   r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
   assert r[0]==123 and bytes(u.mem_read(r[1],16)).startswith(b'codex_bt_pcm_1\0')
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):
  self.m=Machine(self.blob,dict(self.names),self.wn)
  self.assertEqual(self.m.event(1),0);self.m.pump()
  self.assertEqual(self.m.command(1),0);self.m.pump()
 def reply(self,index,**kw):self.m.reply(tag=0x43580020+index,payload=b'\0'+P(0xa500+index),**kw)
 def test_only_six_allowlisted_addresses_one_at_a_time(self):
  m=self.m
  for i in range(6):
   self.assertEqual(len(m.sent),i+1)
   req=m.sent[-1];self.assertEqual(req[8:16],struct.pack('<HB',0x104,63)+b'\0'+P(0x0111ae60+(0,2,4,10,14,20)[i]))
   self.assertEqual(req[263],5);self.assertEqual(m.state()[0],1)
   self.reply(i)
  self.assertEqual(m.state()[:5],(0,0x43580025,0,12,1));self.assertFalse(m.allocations)
  self.assertEqual(struct.pack('<3I',*m.state()[8:11]),struct.pack('<6H',*range(0xa500,0xa506)))
 def test_cancel_drains_pending_without_reading_next_address_after_erased_module(self):
  m=self.m;m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump();self.reply(0)
  self.assertEqual(len(m.sent),1);self.assertEqual(m.state()[0],0);self.assertEqual(m.state()[4],3)
  self.assertFalse(m.allocations)
 def test_native_error_stops_without_retry(self):
  self.reply(0,status=6);self.assertEqual(self.m.state()[2],6);self.assertEqual(len(self.m.sent),1)
 def test_controller_status_and_bad_length_stop_without_retry(self):
  m=self.m;m.reply(tag=0x43580020,payload=b'\x12'+P(0))
  self.assertEqual(m.state()[2],0x12);self.assertEqual(len(m.sent),1)
 def test_short_reply_cannot_be_used_as_word(self):
  self.reply(0,length=1);self.assertEqual(self.m.state()[2],0xff);self.assertEqual(len(self.m.sent),1)
 def test_halfword_reply_rejects_nonzero_high_half(self):
  self.m.reply(tag=0x43580020,payload=b'\0'+P(0x10000))
  self.assertEqual(self.m.state()[2],0xfe);self.assertEqual(self.m.state()[3],0)
  self.assertEqual(len(self.m.sent),1)
 def test_stale_or_foreign_reply_does_not_advance(self):
  self.reply(0,source=0x999);self.m.reply(tag=0x43580021,payload=b'\0'+P(1))
  self.assertEqual(len(self.m.sent),1);self.assertEqual(self.m.state()[5],2)
  self.reply(0);self.assertEqual(len(self.m.sent),2)
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
