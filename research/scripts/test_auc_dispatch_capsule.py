"""Execute original MAIN parameter setter/callback and relocated observer.
OSE scheduling and queues are simulated; no hardware or DSP operations allowed.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_chip_capsule import Machine as ChipMachine,HEAP,STATE,CODE,P
from test_bt_native import DATA,BASE,RAW
from build_auc_dispatch_capsule import build,OUT
from build_ram_loader import symbols,sha
AUC=0x9876;SLOT=0x4c04a748;ORIGINAL=0x448fc949
class Machine(ChipMachine):
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_map(0x4c048000,0x3000)
  self.u.mem_write(0x4c0ba0bc,P(AUC));self.u.mem_write(SLOT,P(ORIGINAL)+P(0x448fca95))
  self.in_auc=False;self.auc_requests=[];self.original_events=[]
 def hook(self,u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
  if a in (0x44149d26,0x44149d3a):
   assert r[0]==123 and bytes(u.mem_read(r[1],12))==b'codex_auc_1\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
  elif a==0x4418fdf0 and self.in_auc:result=AUC
  elif a==0x4418fce8 and r[1]==AUC:
   ptr=self.word(r[0]);length=self.allocations.pop(ptr);self.sources.pop(ptr)
   self.auc_requests.append(bytes(u.mem_read(ptr,length)));u.mem_write(r[0],P(0));result=0
  elif (0x448faa34<=a<0x448faa90 or 0x448faa90<=a<0x448faaec or
        0x448fad94<=a<0x448fae10 or 0x4490ca70<=a<0x4490caac or 0x4490c95c<=a<0x4490c960 or
        0x448fc948<=a<0x448fca88):
   self.trace.append(a)
   if a==0x448fc948:self.original_events.append(bytes(u.mem_read(r[0],2)))
   return
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def execute_request(self):
  req=self.auc_requests[-1];self.u.mem_write(DATA+512,req)
  self.in_auc=True
  try:return self.call(0x448faa91,struct.unpack_from('<h',req,10)[0],DATA+526,struct.unpack_from('<H',req,12)[0])
  finally:self.in_auc=False
 def reply(self,source=AUC,tag=None,status=0):
  tag=struct.unpack_from('<I',self.auc_requests[-1],4)[0] if tag is None else tag
  p=self.allocate(12,0x3cae,source);self.u.mem_write(p,struct.pack('<II',0x3cae,tag)+bytes([status,0,0,0]));self.queue.append(p);self.pump()
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def launch(self):
  self.assertEqual(self.m.event(1),0);self.m.pump();self.assertEqual(self.m.state()[4],2)
 def begin(self):
  self.launch();self.assertEqual(self.m.command(1),0);self.m.pump()
  self.assertEqual(self.m.state()[0],1)
 def test_exact_request_original_callbacks_and_restored_pointer(self):
  self.begin();m=self.m
  self.assertEqual(m.auc_requests,[struct.pack('<II',0x3c76,0x43590002)+bytes.fromhex('00000d0001000000')])
  before=bytes(m.u.mem_read(0x4c048000,0x3000));self.assertEqual(m.execute_request(),0)
  self.assertEqual(m.original_events,[b'\0\0',b'\1\0'])
  self.assertEqual(bytes(m.u.mem_read(0x4c048000,0x3000)),before)
  m.reply();v=m.state();self.assertEqual(v[:5],(0,0x43590002,0,0,1))
  self.assertEqual(v[8:16],(0,0,2,1,1,0,AUC,1));self.assertEqual(v[24:],(ORIGINAL,AUC))
  self.assertFalse(m.allocations);self.assertEqual(m.word(HEAP+20),0)
 def test_cancel_restores_callback_before_reply_and_survives_erased_launcher(self):
  self.begin();m=self.m;m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
  self.assertEqual(m.word(SLOT),ORIGINAL);self.assertEqual(m.execute_request(),0);m.reply()
  self.assertEqual(m.state()[4],3);self.assertEqual(m.state()[10:12],(0,0));self.assertFalse(m.allocations)
 def test_reply_after_module_erasure_still_restores_pointer(self):
  self.begin();m=self.m;m.u.mem_write(CODE,bytes(65536));m.execute_request();m.reply()
  self.assertEqual(m.word(SLOT),ORIGINAL);self.assertEqual(m.state()[15],1)
 def test_foreign_callback_is_forwarded_but_not_sampled(self):
  self.begin();m=self.m;m.u.mem_write(DATA+512,b'\1\0')
  self.assertEqual(m.call(m.word(SLOT),DATA+512),1);m.reply()
  self.assertEqual(m.state()[10:12],(1,0));self.assertEqual(m.state()[15],0)
 def test_foreign_pointer_is_never_overwritten_and_owner_is_pinned(self):
  self.begin();m=self.m;m.u.mem_write(SLOT,P(0x400001));m.reply()
  self.assertEqual(m.word(SLOT),0x400001);self.assertEqual(m.state()[0],2)
  self.assertEqual(m.state()[2],2);self.assertEqual(m.word(HEAP+20),1);self.assertEqual(m.command(1),-1)
 def test_foreign_reply_or_stale_tag_does_not_restore_early(self):
  self.begin();m=self.m;hook=m.word(SLOT);m.reply(source=1);m.reply(tag=1)
  self.assertEqual(m.word(SLOT),hook);self.assertEqual(m.state()[5],2);m.execute_request();m.reply();self.assertEqual(m.word(SLOT),ORIGINAL)
 def test_busy_never_queues_duplicate(self):
  self.begin();m=self.m
  for _ in range(10):self.assertEqual(m.command(1),-1)
  self.assertEqual(len(m.auc_requests),1)
 def test_reopen_reuses_worker_and_persistent_code(self):
  self.begin();m=self.m;m.execute_request();m.reply();m.event(3);m.u.mem_write(STATE,bytes(108));self.launch()
  self.assertEqual(m.create_count,1);self.assertEqual(m.heap_allocs,1)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for address,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(0x4c0495c2,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   with self.subTest(address=address):
    self.setUp();self.launch();m=self.m;m.u.mem_write(address,value);m.command(1);m.pump()
    self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests);self.assertEqual(m.word(HEAP+20),0)
 def test_fingerprint_mismatch_prevents_worker(self):
  self.m.u.mem_write(0x448fc948,P(0));self.assertEqual(self.m.event(1),-1);self.assertEqual(self.m.create_count,0)
 def test_cancel_before_read_never_hooks(self):
  self.launch();m=self.m;m.command(1);m.event(3);m.pump();self.assertFalse(m.auc_requests);self.assertEqual(m.word(SLOT),ORIGINAL)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'hardware_executed':False,'original_parameter_setter_and_callback_executed':True,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
