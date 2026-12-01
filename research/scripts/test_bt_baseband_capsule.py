"""Read-only controller probe through stock HCI wrapper; no live device IO."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_capsule import Machine as CapsuleMachine,HEAP,API,STATE,MESSAGE
from test_bt_owner import MMI,WORKER
from test_bt_native import CODE,DATA,PID,P
from build_bt_baseband_capsule import build,OUT
from build_ram_loader import symbols,sha
class Machine(CapsuleMachine):
 def __init__(self,blob,names,worker_names):
  worker_names=dict(worker_names);worker_names['bt_owner_entry']=worker_names['bt_radio_entry']
  super().__init__(blob,names,worker_names)
  self.u.mem_map(0x4c04b000,4096);self.u.mem_write(0x4c04b2ed,b'\x01\x00\x02\x03\x04')
 def hook(self,u,a,size,data):
  if a==0x44ca3be8:
   u.reg_write(UC_ARM_REG_R0,WORKER);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if 0x44c072d8<=a<0x44c07360:
   self.trace.append(a);return
  if a in (0x44149d26,0x44149d3a):
   r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
   assert r[0]==123 and bytes(u.mem_read(r[1],20)).startswith(b'codex_bt_baseband_1\0')
   ret=self.env
   if a==0x44149d3a:self.env=r[2];ret=1
   u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def state(self):return struct.unpack('<26I',self.u.mem_read(HEAP+16+28,104))
 def reply(self,source=PID,tag=0x43520002,status=0,payload=bytes.fromhex('070002000123020056780d00'),length=None):
  ptr=self.allocate(232,0x3eb3,source)
  b=bytearray(232);struct.pack_into('<II',b,0,0x3eb3,tag);b[8]=status
  b[10:10+len(payload)]=payload
  self.u.mem_write(ptr,bytes(b));self.queue.append(ptr);self.pump()
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names)
 def launch(self):
  self.assertEqual(self.m.event(1),0);self.m.pump();self.assertEqual(self.m.state()[4],2)
 def begin(self):
  self.launch();self.assertEqual(self.m.command(1),0);self.m.pump();self.assertEqual(self.m.state()[0],1)
 def test_exact_stock_async_wrapper_and_fixed_read_command(self):
  self.begin();m=self.m;s=m.sent[0]
  self.assertEqual(s,struct.pack('<II',0x3e0e,0x43520002));self.assertIn(0x44c072d8,m.trace)
  m.reply();v=m.state();self.assertEqual(v[:5],(0,0x43520002,0,12,1))
  self.assertEqual(struct.pack('<16I',*v[8:24])[:12],bytes.fromhex('070002000123020056780d00'))
  self.assertEqual(struct.pack('<2I',*v[24:]),b'\x01\0\x02\x03\x04\0\0\0')
  self.assertEqual(m.command(0),0);self.assertEqual(m.word(MESSAGE+68),116)
  self.assertFalse(m.allocations)
 def test_module_erased_after_cancel_late_reply_still_drained(self):
  self.begin();m=self.m;m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump();m.reply()
  self.assertEqual(m.word(HEAP+16+4),0);self.assertFalse(m.allocations);self.assertFalse(m.heap_frees)
 def test_wrong_sender_and_stale_tag_do_not_complete(self):
  self.begin();m=self.m;m.reply(source=0x999);m.reply(tag=0x43520001)
  self.assertEqual(m.state()[0],1);self.assertEqual(m.state()[5],2)
  m.reply();self.assertEqual(m.state()[0],0)
 def test_pending_operation_has_no_retry_or_queue_flood(self):
  self.begin();m=self.m
  for _ in range(10):self.assertEqual(m.command(1),-1);m.event(2)
  self.assertEqual(len(m.sent),1);self.assertFalse(m.queue);self.assertEqual(m.state()[0],1)
 def test_cancel_before_read_never_sends_hci(self):
  self.launch();self.m.command(1);self.m.event(3);self.m.pump()
  self.assertFalse(self.m.sent);self.assertEqual(self.m.word(HEAP+20),0)
 def test_uninitialized_padding_not_exposed(self):
  self.begin();m=self.m;m.reply(payload=bytes([0xa5])*220)
  v=m.state();b=struct.pack('<16I',*v[8:24]);self.assertEqual(v[3],12)
  self.assertEqual(b[1],0);self.assertEqual(b[3],0);self.assertEqual(b[7],0)
  self.assertEqual(b[12:],bytes(52));self.assertEqual(v[24],0x03020001)
 def test_native_failure_releases_pending_request_without_retry(self):
  self.begin();self.m.reply(status=6,payload=b'');v=self.m.state()
  self.assertEqual(v[2],6);self.assertEqual(v[0],0);self.assertEqual(len(self.m.sent),1)
 def test_detach_and_reopen_reuses_same_copied_process(self):
  self.begin();self.m.reply();self.m.event(3);self.m.u.mem_write(STATE,bytes(108));self.launch()
  self.assertEqual(self.m.create_count,1);self.assertEqual(self.m.heap_allocs,1)
 def test_firmware_signature_mismatch_does_not_create_process(self):
  self.m.u.mem_write(0x44c07354,P(0));self.assertEqual(self.m.event(1),-1)
  self.assertEqual(self.m.create_count,0);self.assertFalse(self.m.sent)
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,
  'hardware_executed':False,'original_baseband_request_wrapper_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes()),'worker_sha256':sha((OUT/'worker.payload').read_bytes())},indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
