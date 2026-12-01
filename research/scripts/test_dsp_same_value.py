"""Native AUC lifecycle and actual relocated probe; DSP MMIO is simulated.

The model intentionally constrains the one write to the ABI verified in
test_dsp_native_window. Hardware address decoding remains a live-test question.
"""
import json,struct,unittest
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_auc_dispatch_capsule import Machine as AucMachine,Tests as AucTests,P,SLOT,ORIGINAL
from test_dsp_block_reader import Machine as BlockMachine
from test_bt_chip_capsule import HEAP
from build_dsp_same_value import build,OUT
from build_ram_loader import symbols,sha
CONTROL,ADDRESS,DATA,GATE=0xfa040024,0xfa040028,0xfa04002c,0xf9090014
RECIPE=(0x08000200,0,0,0x30101010,0,0,0x0cb20cb2,0,0x0001001e,0x00320000,0x00001f40,0,0x00010001)
class Machine(AucMachine):
 call=BlockMachine.call
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_map(0xfa040000,4096);self.u.mem_map(0xf9090000,4096)
  self.u.mem_write(0x4c0495c2,b'\2')
  self.pairs={0x80:0x4eff0602,0xb10c:0x100,0x2e2a:0x12345678,0x2e46:0x000103e7}
  self.pairs.update({0x2e2c+2*i:v for i,v in enumerate(RECIPE)})
  self.current_word=0;self.pending=False;self.commands=[];self.gate_writes=[];self.mmio=[]
  self.waits=0;self.total_waits=0;self.delay=0;self.timeout_at=None;self.cancel_after=None
  self.break_alias=False;self.corrupt_after_write=None;self.create_error=None;self.starts=0
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.mmio_write,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_READ,self.mmio_read,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.gate_write,begin=0xf9090000,end=0xf9090fff)
 def hook(self,u,a,size,data):
  if a==0x4418fff4:self.starts+=1
  if a==0x4418fdd4 and self.create_error is not None:
   u.reg_write(UC_ARM_REG_R0,self.create_error);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if a in (0x44149d26,0x44149d3a):
   bid=u.reg_read(UC_ARM_REG_R0);key=u.reg_read(UC_ARM_REG_R1);value=u.reg_read(UC_ARM_REG_R2)
   assert bid==123 and bytes(u.mem_read(key,13))==b'codex_dsp_w1\0'
   result=self.env
   if a==0x44149d3a:self.env=value;result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def gate_write(self,u,access,a,size,value,data):
  assert self.in_auc and a==GATE and size==2
  assert (int.from_bytes(u.mem_read(a,2),'little')^value)&~4==0
  self.gate_writes.append(value)
 def mmio_write(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (CONTROL,ADDRESS,DATA)
  self.mmio.append((a,value))
  if a==ADDRESS:
   assert not self.pending and value in (*self.pairs,0x2e2d)
   self.current_word=value
  elif a==DATA:
   assert not self.pending and self.current_word==0x2e2d and value==0x08000200
  else:
   assert not self.pending and value in (1,2)
   if value==1:
    assert self.current_word==0x2e2d and self.word(DATA)==0x08000200
    assert self.word(HEAP+16+216)==1
    self.pairs[0x2e2c]=self.word(DATA)
    if self.corrupt_after_write is not None:self.pairs[self.corrupt_after_write]^=1
   self.commands.append((value,self.current_word));self.pending=True;self.waits=0
 def mmio_read(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (CONTROL,DATA)
  if a==CONTROL and self.pending:
   self.waits+=1;self.total_waits+=1
   if len(self.commands)!=self.timeout_at and self.waits>self.delay:
    u.mem_write(a,P(0));self.pending=False
    if len(self.commands)==self.cancel_after:u.mem_write(HEAP+16+8,P(1))
  elif a==DATA:
   assert not self.pending
   value=self.pairs[self.current_word&~1]
   if self.current_word==0x2e2d and self.break_alias:value^=1
   u.mem_write(a,P(value))
class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def finish(self):
  self.m.execute_request();self.m.reply();self.assertEqual(self.m.word(SLOT),ORIGINAL)
  return self.m.state()[16:24]
 def writes(self):return [x for x in self.m.commands if x[0]==1]
 def test_complete_same_pair_and_all_config_neighbors_unchanged(self):
  self.begin();before=dict(self.m.pairs);v=self.finish()
  self.assertEqual(v,(0,6,0,0x08000200,0x08000200,0,34,1))
  self.assertEqual(self.writes(),[(1,0x2e2d)]);self.assertEqual(self.m.pairs,before)
 def test_one_write_per_owner_even_across_launcher_reopen(self):
  self.begin();self.finish();m=self.m;m.event(3);self.launch()
  n=len(m.mmio);m.command(1);m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(v[7],1)
  self.assertEqual(len(m.mmio),n);self.assertEqual(len(self.writes()),1)
 def test_each_guarded_signature_and_recipe_pair_blocks_write(self):
  for address in (0x80,0xb10c,*(0x2e2c+2*i for i in range(13))):
   with self.subTest(address=address):
    self.setUp();self.begin();self.m.pairs[address]^=1;v=self.finish()
    self.assertEqual(v[0],4);self.assertFalse(self.writes())
 def test_odd_read_must_match_before_write(self):
  self.begin();self.m.break_alias=True;v=self.finish()
  self.assertEqual(v[0:2],(4,3));self.assertFalse(self.writes())
 def test_each_postwrite_recipe_and_outer_neighbor_mismatch_rejected(self):
  for address in (0x2e2a,0x2e46,*(0x2e2c+2*i for i in range(13))):
   with self.subTest(address=address):
    self.setUp();self.begin();self.m.corrupt_after_write=address;v=self.finish()
    self.assertEqual(v[0:2],(6,5));self.assertEqual(v[7],1);self.assertEqual(len(self.writes()),1)
 def test_timeout_at_every_transaction_never_retries_or_continues(self):
  for index in range(1,35):
   with self.subTest(index=index):
    self.setUp();self.begin();self.m.timeout_at=index;v=self.finish()
    self.assertEqual(v[0],3);self.assertEqual(len(self.m.commands),index)
    self.assertEqual(v[6],index-1+2048);self.assertEqual(v[7],int(index>=19))
    self.assertLessEqual(len(self.writes()),1)
 def test_total_budget_is_bounded_before_and_after_write(self):
  for delay,written,commands in ((511,0,16),(255,1,32)):
   self.setUp();self.begin();self.m.delay=delay;v=self.finish()
   self.assertEqual(v[0],3);self.assertEqual(v[6],8192);self.assertEqual(v[7],written)
   self.assertEqual(len(self.m.commands),commands)
 def test_cancel_at_every_completed_transaction_no_next_transaction(self):
  for index in range(1,35):
   self.setUp();self.begin();self.m.cancel_after=index;v=self.finish()
   self.assertEqual(len(self.m.commands),index)
   self.assertEqual(v[0],5 if index<34 else 0)
   self.assertEqual(v[7],int(index>=19))
 def test_busy_and_no_open_audio_path_do_not_issue_commands(self):
  self.begin();self.m.u.mem_write(CONTROL,P(1));v=self.finish()
  self.assertEqual(v[0],1);self.assertFalse(self.m.commands)
  self.setUp();self.begin();self.m.u.mem_write(0x4c0495c2,b'\0');v=self.finish()
  self.assertEqual(v[0],7);self.assertFalse(self.m.mmio);self.assertFalse(self.m.gate_writes)
 def test_gate_bits_restored_on_success_and_write_timeout(self):
  for initial in (0,4,0x5dfb,0x5dff,0xffff):
   for timeout in (None,19):
    self.setUp();self.begin();self.m.u.mem_write(GATE,struct.pack('<H',initial));self.m.timeout_at=timeout;v=self.finish()
    self.assertEqual(v[5],initial|(initial<<16))
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests);self.assertFalse(m.mmio)
 def test_ping_and_invalid_commands_never_touch_DSP(self):
  self.launch()
  for command in (2,5,32,255):self.assertEqual(self.m.command(command),-1)
  self.assertFalse(self.m.mmio);self.assertFalse(self.m.gate_writes)
 def test_native_CREATE_error_never_starts(self):
  self.m.create_error=0x20001;self.assertEqual(self.m.event(1),-1)
  self.assertEqual(self.m.starts,0);self.assertFalse(self.m.mmio)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'MMIO_simulated':True,'original_AUC_callback_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
