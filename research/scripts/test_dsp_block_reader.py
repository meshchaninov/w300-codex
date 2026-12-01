"""Real relocated worker/native AUC callbacks; DSP read window simulated."""
import json,struct,unittest
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_SP
from test_auc_dispatch_capsule import Machine as AucMachine,Tests as AucTests,P,SLOT,ORIGINAL
from test_bt_chip_capsule import HEAP,MESSAGE
from build_dsp_block_reader import build,OUT
from build_ram_loader import symbols,sha
from test_bt_native import REGS,STACK,STOP,CODE
REGIONS=((0x80,192),(0x2e2c,16),(0x2b70,16),(0xb0f0,24))
class Machine(AucMachine):
 def call(self,name,*args):
  # Larger resident data/code initialization and the bounded8192-poll case
  # exceed the original tiny single-read harness's20000-instruction cap.
  u=self.u
  for reg,val in zip(REGS,(*args,0,0,0,0)[:4]):u.reg_write(reg,val)
  u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
  entry=CODE+self.names[name] if isinstance(name,str) else name
  u.emu_start(entry|1,STOP,count=300000)
  assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
  r=u.reg_read(UC_ARM_REG_R0);return r if r<0x80000000 else r-0x100000000
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_map(0x4c023000,4096);self.u.mem_map(0xfa040000,4096);self.u.mem_map(0xf9090000,4096)
  self.u.mem_write(0x4c023834,b'\2');self.current_word=0;self.mmio=[];self.gate_writes=[]
  self.pending=False;self.delay=0;self.waits=0;self.total_waits=0;self.commands=0
  self.timeout_at=None;self.cancel_at=None;self.create_error=None;self.starts=0
  self.u.hook_add(UC_HOOK_MEM_READ,self.mmio_read,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.mmio_write,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.gate_write,begin=0xf9090000,end=0xf9090fff)
 def hook(self,u,a,size,data):
  if a==0x4418fff4:self.starts+=1
  if a==0x4418fdd4 and self.create_error is not None:
   u.reg_write(UC_ARM_REG_R0,self.create_error);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if a in (0x44149d26,0x44149d3a):
   bid=u.reg_read(UC_ARM_REG_R0);key=u.reg_read(UC_ARM_REG_R1);value=u.reg_read(UC_ARM_REG_R2)
   assert bid==123 and bytes(u.mem_read(key,13))==b'codex_dsp_b1\0'
   result=self.env
   if a==0x44149d3a:self.env=value;result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def gate_write(self,u,access,a,size,value,data):
  assert self.in_auc and a==0xf9090014 and size==2
  assert (int.from_bytes(u.mem_read(a,2),'little')^value)&~4==0
  self.gate_writes.append(value)
 def mmio_write(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (0xfa040024,0xfa040028)
  self.mmio.append((a,value))
  if a==0xfa040028:
   assert value%2==0 and any(start<=value<start+count*2 for start,count in REGIONS)
   self.current_word=value
  else:
   assert value==2 and not self.pending
   self.pending=True;self.waits=0;self.commands+=1
 def mmio_read(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (0xfa040024,0xfa04002c)
  if a==0xfa040024 and self.pending:
   self.waits+=1;self.total_waits+=1
   if self.commands!=self.timeout_at and self.waits>self.delay:
    u.mem_write(a,P(0));self.pending=False
  elif a==0xfa04002c:
   assert not self.pending
   u.mem_write(a,P((self.current_word<<16)|(self.current_word+1)))
   if self.commands==self.cancel_at:u.mem_write(HEAP+16+8,P(1))
class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def chunk(self,index):
  self.assertEqual(self.m.command(32+index),0)
  size=self.m.word(MESSAGE+68);return struct.unpack('<'+'I'*(size//4),self.m.u.mem_read(MESSAGE+72,size))
 def test_all_fixed_regions_and_chunks_with_exact_pairs(self):
  self.launch();m=self.m
  for index,(start,count) in enumerate(REGIONS,1):
   self.assertEqual(m.command(index),0);m.pump();m.execute_request();m.reply()
   self.assertEqual(m.state()[16],0);self.assertEqual(m.state()[19],count)
   actual=[]
   for part in range((count+23)//24):
    row=self.chunk(part)
    self.assertEqual(row[1:4],(index,part*24,count));self.assertEqual(row[5],start+part*48)
    self.assertEqual(row[0],m.state()[1]);actual.extend(row[8:])
   self.assertEqual(actual,[((start+i*2)<<16)|(start+i*2+1) for i in range(count)])
   self.assertEqual(m.command(32+(count+23)//24),-1)
  self.assertEqual(m.commands,sum(n for _,n in REGIONS));self.assertEqual(m.word(SLOT),ORIGINAL)
 def test_no_copy_before_read_or_during_next_read(self):
  self.launch();m=self.m;self.assertEqual(m.command(32),-1)
  m.command(1);m.pump();self.assertEqual(m.command(32),-1);m.execute_request();m.reply();self.chunk(0)
  m.command(2);self.assertEqual(m.command(32),-1);m.pump();self.assertEqual(m.command(32),-1)
 def test_timeout_keeps_partial_data_unpublished_and_restores_gate(self):
  self.begin();m=self.m;m.u.mem_write(0xf9090014,(0x5dfb).to_bytes(2,'little'));m.timeout_at=3
  m.execute_request();m.reply();self.assertEqual(m.state()[16],3);self.assertEqual(m.state()[19],2)
  self.assertEqual(m.total_waits,2050);self.assertEqual(m.command(32),-1)
  self.assertEqual(m.state()[21],0x5dfb5dfb);self.assertEqual(m.word(SLOT),ORIGINAL)
 def test_total_budget_stops_before_an_extra_command(self):
  self.begin();m=self.m;m.delay=1023;m.execute_request();m.reply()
  self.assertEqual(m.commands,8);self.assertEqual(m.total_waits,8192)
  self.assertEqual(m.state()[16],3);self.assertEqual(m.state()[19],8);self.assertEqual(m.command(32),-1)
 def test_cancel_mid_block_never_publishes_partial_data(self):
  self.begin();m=self.m;m.cancel_at=3;m.execute_request();m.reply()
  self.assertEqual(m.commands,3);self.assertEqual(m.state()[16],5);self.assertEqual(m.command(32),-1)
  self.assertEqual(m.word(SLOT),ORIGINAL)
 def test_busy_window_writes_no_read_command(self):
  self.begin();m=self.m;m.u.mem_write(0xfa040024,P(1));m.execute_request();m.reply()
  self.assertEqual(m.state()[16],1);self.assertFalse(m.mmio);self.assertEqual(m.command(32),-1)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests);self.assertFalse(m.mmio)
 def test_open_audio_path_and_preexisting_gate_bits_are_preserved(self):
  for initial in (0,4,0x5dfb,0x5dff,0xffff):
   self.setUp();self.begin();m=self.m;m.u.mem_write(0x4c0495c2,b'\2')
   m.u.mem_write(0xf9090014,initial.to_bytes(2,'little'));m.execute_request();m.reply()
   self.assertEqual(m.state()[21],initial|(initial<<16));self.assertEqual(m.u.mem_read(0x4c0495c2,1),b'\2')
 def test_no_mmio_during_ping_and_no_invalid_region_or_chunk(self):
  self.launch();m=self.m
  for command in (5,31,40,255):self.assertEqual(m.command(command),-1)
  self.assertFalse(m.mmio);self.assertFalse(m.gate_writes)
 def test_failed_native_CREATE_never_reaches_START(self):
  m=self.m;m.create_error=0x20001;self.assertEqual(m.event(1),-1)
  self.assertEqual(m.starts,0);self.assertFalse(m.allocations);self.assertFalse(m.mmio)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'hardware_executed':False,'MMIO_simulated':True,'original_AUC_callback_executed':True,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
