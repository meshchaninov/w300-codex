"""Relocated DSP read capsule + original AUC setter, with simulated read window.
No hardware accesses. Inherits callback ownership/cancellation regressions.
"""
import json,unittest
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_auc_dispatch_capsule import Machine as AucMachine,Tests as AucTests,P,SLOT,ORIGINAL
from build_dsp_read_capsule import build,OUT
from build_ram_loader import symbols,sha

class Machine(AucMachine):
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_map(0x4c023000,4096);self.u.mem_map(0xfa040000,4096);self.u.mem_map(0xf9090000,4096)
  self.u.mem_write(0x4c023834,b'\2');self.u.mem_write(0xfa040028,P(0x1234));self.u.mem_write(0xfa04002c,P(0x4eff0602))
  self.mmio=[];self.pending=False;self.delay=0;self.control_reads=0;self.foreign=False
  self.create_error=None;self.start_calls=0
  self.gate_writes=[]
  self.u.hook_add(UC_HOOK_MEM_READ,self.mmio_read,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.mmio_write,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.gate_write,begin=0xf9090000,end=0xf9090fff)
 def hook(self,u,a,size,data):
  if a==0x4418fff4:self.start_calls+=1
  if a==0x4418fdd4 and self.create_error is not None:
   u.reg_write(UC_ARM_REG_R0,self.create_error);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if a in (0x44149d26,0x44149d3a):
   bid=u.reg_read(UC_ARM_REG_R0);key=u.reg_read(UC_ARM_REG_R1);value=u.reg_read(UC_ARM_REG_R2)
   assert bid==123 and bytes(u.mem_read(key,12))==b'codex_dsp_6\0'
   result=self.env
   if a==0x44149d3a:self.env=value;result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def gate_write(self,u,access,address,size,value,data):
  assert self.in_auc and address==0xf9090014 and size==2
  old=int.from_bytes(u.mem_read(address,2),'little')
  assert (old^value)&~4==0
  self.gate_writes.append(value)
 def mmio_write(self,u,access,address,size,value,data):
  assert self.in_auc and size==4
  assert address in (0xfa040024,0xfa040028)
  self.mmio.append(('write',address,value))
  if address==0xfa040024:
   assert value==2;self.pending=True
  else:assert value in (0x80,0xaf16,0xb10c,0x9e4f,0x1422,0x130e,0x2e30,0x2b80,0x2b84)
 def mmio_read(self,u,access,address,size,value,data):
  assert self.in_auc and size==4
  self.mmio.append(('read',address))
  if address==0xfa040024 and self.pending:
   self.control_reads+=1
   if self.control_reads>self.delay:
    u.mem_write(address,P(0));self.pending=False
    if self.foreign:u.mem_write(0xfa040028,P(0x5678))

class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def test_each_allowlisted_address_and_rejects_invalid_index(self):
  self.launch();m=self.m
  for index,address in enumerate((0x80,0xaf16,0xb10c,0x9e4f,0x1422,0x130e,0x2e30,0x2b80,0x2b84),1):
   self.assertEqual(m.command(index),0);m.pump();m.execute_request();m.reply()
   self.assertEqual(m.state()[23],address);self.assertEqual(m.word(0xfa040028),address)
   self.assertEqual(m.word(SLOT),ORIGINAL)
  n=len(m.mmio)
  for index in (10,128,255):self.assertEqual(m.command(index),-1)
  self.assertEqual(len(m.mmio),n)
 def test_single_bounded_read_uses_native_write_only_address(self):
  self.begin();m=self.m;m.delay=4;m.execute_request();m.reply()
  self.assertEqual(m.state()[16:24],(0,0,0,0x4eff0602,2,0,4,0x80))
  self.assertEqual([x for x in m.mmio if x[0]=='write'],[('write',0xfa040028,0x80),('write',0xfa040024,2)])
  self.assertNotIn(('read',0xfa040028),m.mmio)
  self.assertEqual(m.word(SLOT),ORIGINAL)
 def test_busy_window_is_not_touched(self):
  self.begin();m=self.m;m.u.mem_write(0xfa040024,P(7));m.execute_request();m.reply()
  self.assertEqual(m.state()[16:20],(1,7,0,0));self.assertFalse(any(x[0]=='write' for x in m.mmio))
 def test_timeout_is_finite_and_does_not_reset_hardware(self):
  self.begin();m=self.m;m.delay=5000;m.execute_request();m.reply()
  self.assertEqual(m.state()[16],3);self.assertEqual(m.state()[22],2048)
  self.assertEqual(m.control_reads,2048);self.assertEqual(m.word(SLOT),ORIGINAL)
  self.assertEqual([x for x in m.mmio if x[0]=='write'],[('write',0xfa040028,0x80),('write',0xfa040024,2)])
 def test_address_register_need_not_echo_request(self):
  self.begin();m=self.m;m.foreign=True;m.execute_request();m.reply()
  self.assertEqual(m.state()[16],0);self.assertEqual(m.word(0xfa040028),0x5678)
  self.assertIn(('read',0xfa04002c),m.mmio)
  self.assertNotIn(('read',0xfa040028),m.mmio)
 def test_cancel_prevents_window_command(self):
  self.begin();m=self.m;m.event(3);m.pump();m.execute_request();m.reply();self.assertFalse(m.mmio)
 def test_native_CREATE_error_PID_never_reaches_START(self):
  self.m.create_error=0x20001
  self.assertEqual(self.m.event(1),-1)
  self.assertEqual(self.m.start_calls,0);self.assertFalse(self.m.mmio)
  self.assertFalse(self.m.allocations)
 def test_gate_restored_and_unrelated_bits_preserved(self):
  for initial in (0,4,0x5dfb,0x5dff,0xffff):
   for busy,delay in ((False,0),(True,0),(False,5000)):
    with self.subTest(initial=initial,busy=busy,delay=delay):
     self.setUp();self.begin();m=self.m
     m.u.mem_write(0xf9090014,initial.to_bytes(2,'little'))
     if busy:m.u.mem_write(0xfa040024,P(7))
     m.delay=delay;m.execute_request();m.reply()
     self.assertEqual(int.from_bytes(m.u.mem_read(0xf9090014,2),'little'),initial)
     self.assertEqual(m.state()[21],initial|(initial<<16))
     self.assertEqual(m.gate_writes,[] if initial&4 else [initial|4,initial])
 def test_default_ping_does_not_touch_gate(self):
  m=self.m;self.assertEqual(m.event(1),0);m.pump()
  self.assertFalse(m.gate_writes);self.assertFalse(m.mmio)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for address,value,mask in ((0x4c04a738,b'\1',4),(0x4c0495db,b'\1',8),(SLOT,P(1),1),(SLOT+4,P(1),2)):
   with self.subTest(address=address):
    self.setUp();self.launch();m=self.m;m.u.mem_write(address,value);m.command(1);m.pump()
    self.assertEqual(m.state()[2:4],(1,mask));self.assertFalse(m.auc_requests)
    self.assertEqual(m.state()[10:24],(0,)*14)
 def test_active_paths_original_callback_has_no_audio_state_side_effects(self):
  for count in (1,2,255):
   with self.subTest(count=count):
    self.setUp();m=self.m;m.u.mem_write(0x4c0495c2,bytes([count]));self.begin()
    before=bytes(m.u.mem_read(0x4c048000,0x3000))
    self.assertEqual(m.execute_request(),0)
    self.assertEqual(m.original_events,[b'\0\0',b'\1\0'])
    self.assertEqual(bytes(m.u.mem_read(0x4c048000,0x3000)),before)
    m.reply();self.assertEqual(m.state()[11],1);self.assertEqual(m.state()[15],1)
 def test_refused_second_request_does_not_publish_old_sample(self):
  self.begin();m=self.m;m.execute_request();m.reply();self.assertEqual(m.state()[15],1)
  m.u.mem_write(0x4c0495db,b'\1');m.command(1);m.pump()
  self.assertEqual(m.state()[2:4],(1,8));self.assertEqual(m.state()[10:24],(0,)*14)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'hardware_executed':False,'original_AUC_setter_executed':True,'MMIO_simulated':True,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
