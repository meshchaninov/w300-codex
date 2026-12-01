"""Compiled persistent source pulse; real AUC callback, mocked DSP/transport."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_dsp_same_value import Machine as ReadMachine,RECIPE,CONTROL,ADDRESS,DATA,GATE,HEAP,P,SLOT,ORIGINAL
from test_auc_dispatch_capsule import Tests as AucTests,AUC
from build_dsp_pcm_quiesce import build,OUT
from build_ram_loader import symbols,sha
PACKET,SIGNAL,REPLY=0x10c000,0x10c100,0x10c200
class Machine(ReadMachine):
 def __init__(self,*args):
  super().__init__(*args)
  self.u.mem_write(0x4c0495c2,b'\1');self.u.mem_write(0x4c04966f,b'\0\0\xff\xff\xff')
  self.u.mem_write(0x4c049675,b'\1');self.u.mem_write(0x4c04967c,b'\1')
  self.u.mem_write(0x4c0496c4,P(AUC))
  from build_ram_loader import ROOT
  code=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes()
  for i in range(192):
   a,b=struct.unpack_from('<HH',code,0x100+i*4);self.pairs[0x80+i*2]=(a<<16)|b
  self.pairs.update({0x2b70+i*2:0x12340000+i for i in range(16)})
  self.change_counter=None;self.code_change_at_pause=False;self.pending_ports=[]
  self.port_packets=[];self.port_freed=[];self.ack_timeout=None;self.ack_bad=None
  self.apply_after_wait=False;self.wait_count=0;self.stop_never=False;self.start_never=False
  self.fail_send=None;self.cancel_on_stop=False;self.change_bt=False
 def hook(self,u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)];result=0
  if a in (0x44149d26,0x44149d3a):
   assert r[0]==123 and bytes(u.mem_read(r[1],13))==b'codex_dsp_p2\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
  elif a==0x44ca3be8:
   assert self.in_auc;result=AUC
  elif a==0x449a07c0:
   assert self.in_auc and r[0]==6;result=PACKET
  elif a==0x449a0e60:
   assert self.in_auc and r==[12,PACKET,0]
   packet=bytes(u.mem_read(PACKET,6));self.port_packets.append(packet)
   assert packet in [struct.pack('<3H',op,0,en) for op in (0x902,0x904) for en in (0,1)]
   result=int(len(self.port_packets)==self.fail_send)
   if not result:
    if self.apply_after_wait:self.pending_ports.append(packet)
    else:self.apply_port(packet)
   if self.cancel_on_stop and len(self.port_packets)==1:u.mem_write(HEAP+24,P(1))
  elif a==0x44ca5df8:
   assert self.in_auc
   f=struct.unpack('<2I',u.mem_read(r[1],8))
   if f==(1,0x43445814):
    assert r[0] in (20,40);self.wait_count+=1
    if r[0]==40 and self.change_counter is not None:self.pairs[self.change_counter]^=1
    if self.apply_after_wait:
     for packet in self.pending_ports:self.apply_port(packet)
     self.pending_ports=[]
   else:
    assert r[0]==500 and f in ((1,444),(1,445))
    if len(self.port_packets)!=self.ack_timeout:
     op,slot,port=struct.unpack('<3H',self.port_packets[-1])
     u.mem_write(REPLY,struct.pack('<3H',op+1,slot,port^(len(self.port_packets)==self.ack_bad)))
     u.mem_write(SIGNAL,struct.pack('<2I',f[1],REPLY));result=SIGNAL
  elif a==0x44ca5314:
   assert self.word(r[0])==SIGNAL;self.port_freed.append(SIGNAL);u.mem_write(r[0],P(0))
  elif a==0x449a081c:
   assert r[0] in (PACKET,REPLY);self.port_freed.append(r[0])
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def apply_port(self,packet):
  op,_,enabled=struct.unpack('<3H',packet);mask=0x10000 if op==0x902 else 1
  if (enabled and not self.start_never) or (not enabled and not self.stop_never):
   self.pairs[0x2e44]=(self.pairs[0x2e44]&~mask)|(mask if enabled else 0)
   if not self.pairs[0x2e44] and self.code_change_at_pause:self.pairs[0x82]^=1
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
 def test_pause_both_read_full_code_stable_counters_restore(self):
  self.begin();v=self.finish()
  self.assertEqual(v,(0,6,0x68b5b0d8,0,0x10001,0,449,4))
  self.assertEqual(self.m.port_packets,[struct.pack('<3H',op,0,en) for en in (0,1) for op in (0x902,0x904)])
  self.assertEqual(self.m.wait_count,1)
  self.assertEqual([self.m.pairs[0x2e2c+2*i] for i in range(13)],list(RECIPE))
 def test_one_pause_per_owner(self):
  self.begin();self.finish();m=self.m;m.command(1);m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(len(m.port_packets),4)
 def test_code_before_stop_and_after_stop_checks(self):
  self.begin();self.m.pairs[0x100]^=1;v=self.finish();self.assertEqual(v[0],4);self.assertFalse(self.m.port_packets)
  self.setUp();self.begin();self.m.code_change_at_pause=True;v=self.finish()
  self.assertEqual(v[0],4);self.assertEqual(v[4],0x10001);self.assertEqual(v[7],4)
 def test_each_counter_change_rejects_quiescence_and_restores(self):
  for i in range(16):
   self.setUp();self.begin();self.m.change_counter=0x2b70+i*2;v=self.finish()
   self.assertEqual(v[0],9);self.assertEqual(v[3],1<<i);self.assertEqual(v[4],0x10001);self.assertEqual(v[7],4)
 def test_delayed_internal_events(self):
  self.begin();self.m.apply_after_wait=True;v=self.finish()
  self.assertEqual(v[0],0);self.assertEqual(v[7],4);self.assertEqual(self.m.wait_count,4)
 def test_failed_sink_send_compensates_acknowledged_source_stop(self):
  self.begin();self.m.fail_send=2;v=self.finish()
  self.assertEqual(v[0],19);self.assertEqual(v[1],6);self.assertEqual(v[4],0x10001);self.assertEqual(v[7],3)
 def test_ambiguous_each_command_no_extra_send(self):
  for n in (1,2,3,4):
   for kind in ('ack_timeout','ack_bad'):
    self.setUp();self.begin();setattr(self.m,kind,n);v=self.finish()
    self.assertIn(v[0],(20,21));self.assertEqual(len(self.m.port_packets),n)
 def test_stop_not_observed_still_compensates_source(self):
  self.begin();self.m.stop_never=True;v=self.finish()
  self.assertEqual(v[0],6);self.assertEqual(v[7],2);self.assertEqual(v[4],0x10001)
 def test_cancellation_after_first_stop_restores_without_stopping_sink(self):
  self.begin();self.m.cancel_on_stop=True;v=self.finish()
  self.assertEqual(v[0],5);self.assertEqual(v[7],2);self.assertEqual(v[4],0x10001)
 def test_timeouts_across_guards_stops_code_counters_and_restore(self):
  for index in (1,192,193,206,207,208,209,210,211,300,402,403,418,419,434,435,436,449):
   self.setUp();self.begin();self.m.timeout_at=index;v=self.finish()
   self.assertIn(v[0],(1,3));self.assertEqual(v[7],0 if index<=206 else 2 if index<=208 else 4)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests)
 def test_gate_restored_after_full_stop_read_timeout(self):
  self.begin();self.m.u.mem_write(GATE,struct.pack('<H',0x5dfb));self.m.timeout_at=211
  self.assertEqual(self.finish()[5],0x5dfb5dfb)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_and_transport_mocked':True,'original_AUC_callback_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
