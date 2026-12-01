"""Compiled persistent source pulse; real AUC callback, mocked DSP/transport."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_dsp_same_value import Machine as ReadMachine,RECIPE,CONTROL,ADDRESS,DATA,GATE,HEAP,P,SLOT,ORIGINAL
from test_auc_dispatch_capsule import Tests as AucTests,AUC
from build_dsp_pcm_pause import build,OUT
from build_ram_loader import symbols,sha
PACKET,SIGNAL,REPLY=0x10c000,0x10c100,0x10c200
class Machine(ReadMachine):
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_write(0x4c0495c2,b'\1');self.u.mem_write(0x4c04966f,b'\0\0\xff\xff\xff')
  self.u.mem_write(0x4c049675,b'\1');self.u.mem_write(0x4c04967c,b'\1')
  self.u.mem_write(0x4c0496c4,P(AUC))
  self.port_packets=[];self.port_freed=[];self.ack_timeout=None;self.ack_bad=None
  self.apply_after_wait=False;self.wait_count=0;self.stop_never=False;self.start_never=False
  self.fail_send=None;self.cancel_on_stop=False;self.change_bt=False
 def hook(self,u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)];result=0
  if a in (0x44149d26,0x44149d3a):
   assert r[0]==123 and bytes(u.mem_read(r[1],13))==b'codex_dsp_p1\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
  elif a==0x44ca3be8:
   assert self.in_auc;result=AUC
  elif a==0x449a07c0:
   assert self.in_auc and r[0]==6;result=PACKET
  elif a==0x449a0e60:
   assert self.in_auc and r==[12,PACKET,0]
   packet=bytes(u.mem_read(PACKET,6));self.port_packets.append(packet)
   assert packet in (struct.pack('<3H',0x902,0,0),struct.pack('<3H',0x902,0,1))
   result=int(len(self.port_packets)==self.fail_send)
   if not result and not self.apply_after_wait:self.apply_port()
   if self.cancel_on_stop and len(self.port_packets)==1:u.mem_write(HEAP+24,P(1))
  elif a==0x44ca5df8:
   assert self.in_auc
   f=struct.unpack('<2I',u.mem_read(r[1],8))
   if f==(1,0x43445814):
    assert r[0]==20;self.wait_count+=1
    if self.apply_after_wait:self.apply_port()
   else:
    assert r[0]==500 and f==(1,445)
    if len(self.port_packets)!=self.ack_timeout:
     op,slot,port=struct.unpack('<3H',self.port_packets[-1])
     u.mem_write(REPLY,struct.pack('<3H',op+1,slot,port^(len(self.port_packets)==self.ack_bad)))
     u.mem_write(SIGNAL,struct.pack('<2I',445,REPLY));result=SIGNAL
  elif a==0x44ca5314:
   assert self.word(r[0])==SIGNAL;self.port_freed.append(SIGNAL);u.mem_write(r[0],P(0))
  elif a==0x449a081c:
   assert r[0] in (PACKET,REPLY);self.port_freed.append(r[0])
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def apply_port(self):
  enabled=struct.unpack('<3H',self.port_packets[-1])[2]
  if (enabled and not self.start_never) or (not enabled and not self.stop_never):
   self.pairs[0x2e44]=(enabled<<16)|1
  if self.change_bt:self.pairs[0x2e42]=1
 def mmio_write(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (CONTROL,ADDRESS)
  self.mmio.append((a,value))
  if a==ADDRESS:
   assert not self.pending and value in self.pairs;self.current_word=value
  else:
   assert not self.pending and value==2
   self.commands.append((value,self.current_word));self.pending=True;self.waits=0
class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def finish(self):
  self.m.execute_request();self.m.reply();self.assertEqual(self.m.word(SLOT),ORIGINAL)
  return self.m.state()[16:24]
 def test_source_stopped_resumed_and_all_config_restored(self):
  self.begin();v=self.finish()
  self.assertEqual(v,(0,6,0,1,0x10001,0,32,2))
  self.assertEqual(self.m.port_packets,[struct.pack('<3H',0x902,0,x) for x in (0,1)])
  self.assertEqual([self.m.pairs[0x2e2c+2*i] for i in range(13)],list(RECIPE))
  self.assertEqual(self.m.port_freed,[SIGNAL,REPLY,SIGNAL,REPLY])
 def test_one_pulse_per_persistent_owner(self):
  self.begin();self.finish();m=self.m;m.command(1);m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(len(m.port_packets),2)
 def test_every_recipe_and_base_signature_rejected_before_send(self):
  for a in (0x80,0xb10c,*(0x2e2c+2*i for i in range(13))):
   self.setUp();self.begin();self.m.pairs[a]^=1;v=self.finish()
   self.assertEqual(v[0],4);self.assertFalse(self.m.port_packets)
 def test_path_and_slot_ownership_guards_before_mmio(self):
  for a in (0x4c0495c2,0x4c04966f,0x4c049670,0x4c049671,0x4c049672,0x4c049673,0x4c049675,0x4c04967c):
   self.setUp();self.begin();v=bytes(self.m.u.mem_read(a,1))[0];self.m.u.mem_write(a,bytes([v^1]));s=self.finish()
   self.assertEqual(s[0],7);self.assertFalse(self.m.mmio);self.assertFalse(self.m.port_packets)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests)
 def test_queued_internal_stop_start_waits_then_verifies(self):
  self.begin();self.m.apply_after_wait=True;v=self.finish()
  self.assertEqual(v[0],0);self.assertEqual(self.m.wait_count,2);self.assertEqual(v[7],2)
 def test_failed_stop_readback_still_compensates_exactly_once(self):
  self.begin();self.m.stop_never=True;v=self.finish()
  self.assertEqual(v[0],6);self.assertEqual(v[1],6);self.assertEqual(v[7],2);self.assertEqual(v[4],0x10001)
 def test_cancellation_after_stop_does_not_leave_known_stopped_source(self):
  self.begin();self.m.cancel_on_stop=True;v=self.finish()
  self.assertEqual(v[0],0);self.assertEqual(v[4],0x10001);self.assertEqual(v[7],2)
 def test_ambiguous_stop_or_resume_never_reissued(self):
  for n in (1,2):
   for kind in ('ack_timeout','ack_bad'):
    self.setUp();self.begin();setattr(self.m,kind,n);v=self.finish()
    self.assertIn(v[0],(20,21));self.assertEqual(len(self.m.port_packets),n)
    self.m.command(1);self.m.pump();self.finish();self.assertEqual(len(self.m.port_packets),n)
 def test_mmio_timeout_before_send_no_command_after_stop_one_resume(self):
  for index in range(1,33):
   self.setUp();self.begin();self.m.timeout_at=index;v=self.finish()
   self.assertIn(v[0],(1,3));self.assertEqual(v[7],0 if index<=15 else 2)
   self.assertTrue(all(cmd==2 for cmd,_ in self.m.commands))
 def test_resume_flag_failure_reported_not_success(self):
  self.begin();self.m.start_never=True;v=self.finish()
  self.assertEqual(v[0],6);self.assertEqual(v[1],5);self.assertEqual(v[7],2)
 def test_gate_preserved_on_success_and_failure(self):
  for initial in (0,4,0x5dfb,0x5dff,0xffff):
   for timeout in (None,16):
    self.setUp();self.begin();self.m.u.mem_write(GATE,struct.pack('<H',initial));self.m.timeout_at=timeout
    self.assertEqual(self.finish()[5],initial|(initial<<16))
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_and_transport_mocked':True,'original_AUC_callback_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
