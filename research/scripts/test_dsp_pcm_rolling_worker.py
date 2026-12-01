"""Compiled program transaction; DSP memory/IRQ/API behavior explicitly mocked."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_dsp_pcm_quiesce import Machine as PauseMachine
from test_auc_dispatch_capsule import Tests as AucTests
from test_dsp_same_value import CONTROL,ADDRESS,DATA,HEAP,P,SLOT,ORIGINAL,RECIPE
from build_dsp_pcm_rolling_worker import build,OUT
from build_ram_loader import symbols,sha,ROOT
class Machine(PauseMachine):
 def __init__(self,*args):
  super().__init__(*args);self.pairs[0x2b7a]=0
  d=json.loads((ROOT/'research/w300-dsp-pcm-rolling-candidate.json').read_text())
  self.edits={r['word']:r for r in d['changed_pairs']}
  self.original_code={k:v for k,v in self.pairs.items() if 0x80<=k<0x200}
  self.program_writes=[];self.write_value=0;self.ignore_write=None;self.corrupt_write=None
  self.cancel_on_write=None;self.no_execution=False;self.irq_calls=0
  self.ports={0x4003:9,0x4007:0,0x4008:0,0x401a:list(range(1,9)),0x4016:[]};self.io_writes=[];self.skip_restore=False;self.bad_restore_readback=False
  from build_dsp_pcm_monitor import logical
  self.dsp_code=logical((ROOT/"build/dsp-pcm-rolling-candidate/image.bin").read_bytes())
 def hook(self,u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
  if a in (0x44149d26,0x44149d3a):
   assert r[0]==123 and bytes(u.mem_read(r[1],13))==b'codex_dsp_p8\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if a==0x44ca5df8 and r[0]==40 and self.pairs[0x2e44]==0x10001 and self.word(HEAP+16+260):
   assert self.code_matches(True)
   if not self.no_execution:
    from build_dsp_pcm_rolling import model,DATA
    state=self.pairs[0xd6]&65535
    if not (state==2 and self.skip_restore):
     mem={}
     for word in (0xd4,0xd6,0xd8,0xda):mem[word]=self.pairs[word]>>16;mem[word+1]=self.pairs[word]&65535
     v=model(self.dsp_code,self.ports,mem);self.io_writes+=v['writes'];self.irq_calls+=1
     if state==0 and mem[0xd7]==1 and self.ports[0x4003]&1:
      for batch in range(32):
       self.ports[0x401a]=list(range(batch*4+1,batch*4+5))
       v=model(self.dsp_code,self.ports,mem);self.io_writes+=v['writes'];self.irq_calls+=1
     if state==2 and self.bad_restore_readback:mem[0xd5]=1
     for word in (0xd4,0xd6,0xd8,0xda):self.pairs[word]=(mem[word]<<16)|mem[word+1]
  return super().hook(u,a,size,data)
 def code_matches(self,patched=False):
  for a,old in self.original_code.items():
   expected=self.edits[a]['after'] if patched and a in self.edits else old
   if patched and a in (0xd4,0xd6,0xd8,0xda):continue
   if self.pairs[a]!=expected:return False
  return True
 def apply_port(self,packet):
  _,_,enabled=struct.unpack('<3H',packet)
  if enabled:
   assert self.code_matches(bool(self.word(HEAP+16+260))), 'resumed incomplete/unknown executable code'
  super().apply_port(packet)
 def mmio_write(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (CONTROL,ADDRESS,DATA)
  self.mmio.append((a,value))
  if a==ADDRESS:
   assert not self.pending and (value in self.pairs or value-1 in self.edits);self.current_word=value
  elif a==DATA:
   assert not self.pending and self.current_word-1 in self.edits;self.write_value=value
  else:
   assert not self.pending and value in (1,2)
   if value==1:
    word=self.current_word-1;assert word in self.edits
    assert self.pairs[0x2e42]==0 and self.pairs[0x2e44]==0
    assert self.word(HEAP+16+256)==len(self.program_writes)+1 and self.word(HEAP+16+260)==1
    assert self.write_value in (self.edits[word]['before'],self.edits[word]['after']) or (word==0xd6 and self.write_value==0x10100002)
    self.program_writes.append((word,self.write_value))
    if len(self.program_writes)!=self.ignore_write:self.pairs[word]=self.write_value
    if len(self.program_writes)==self.corrupt_write:self.pairs[0x90]^=1
    if len(self.program_writes)==self.cancel_on_write:u.mem_write(HEAP+24,P(1))
   self.commands.append((value,self.current_word));self.pending=True;self.waits=0
class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def finish(self):
  self.m.execute_request();self.m.reply();self.assertEqual(self.m.word(SLOT),ORIGINAL)
  return self.m.state()[16:24]
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for address,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(address,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests)
 def test_requires_exactly_one_local_auc_owner(self):
  for count in (0,2):
   self.setUp();self.begin();self.m.u.mem_write(0x4c0495c2,bytes([count]));v=self.finish()
   self.assertEqual(v[0],7);self.assertFalse(self.m.port_packets);self.assertFalse(self.m.program_writes)
 def test_full_config_and_program_restoration(self):
  self.begin();v=self.finish();print('SUCCESS SAMPLE',v,flush=True)
  self.assertEqual(v[:6],(0,12,0x68b5b0d8,3,0x10001,0))
  self.assertEqual(v[7],(12<<16)|111);self.assertTrue(self.m.code_matches())
  self.assertEqual(self.m.io_writes,[(0x4007,0x3000),(0x4008,0x1010),(0x4007,0),(0x4008,0)])
  self.assertEqual(struct.unpack('<3I',self.m.u.mem_read(HEAP+16+264,12)),(0x007d007e,0x007f0080,0x00200001))
 def test_absent_rx_data_is_not_reported_as_captured(self):
  self.begin();self.m.ports[0x4003]=8;v=self.finish()
  self.assertEqual(v[:5],(0,12,0x68b5b0d8,3,0x10001))
  self.assertEqual(struct.unpack('<3I',self.m.u.mem_read(HEAP+16+264,12)),(0,0,1))
  self.assertTrue(self.m.code_matches());self.assertEqual(len(self.m.ports[0x401a]),8)
 def test_foreign_physical_config_refused_without_io_changes(self):
  for port in (0x4007,0x4008):
   self.setUp();self.begin();self.m.ports[port]=1;v=self.finish()
   self.assertEqual(v[0],15);self.assertEqual(v[1],12);self.assertFalse(self.m.io_writes);self.assertTrue(self.m.code_matches())
 def test_no_execution_pins_program(self):
  self.begin();self.m.no_execution=True;v=self.finish();self.assertEqual(v[0],14)
  self.assertEqual(len(self.m.port_packets),6);self.assertTrue(self.m.word(HEAP+16+260))
 def test_restore_not_executed_never_erases_restore_code(self):
  self.begin();self.m.skip_restore=True;v=self.finish();self.assertEqual(v[0],14)
  self.assertEqual(len(self.m.program_writes),56);self.assertEqual(len(self.m.port_packets),10)
  self.assertTrue(self.m.word(HEAP+16+260))
 def test_every_write_timeout_pins_without_extra_native_commands(self):
  self.begin();self.finish();positions=[i+1 for i,x in enumerate(self.m.commands) if x[0]==1]
  self.assertEqual(len(positions),111)
  for write,index in enumerate(positions,1):
   if write%16==0:print('fault position',write,'of',len(positions),flush=True)
   self.setUp();self.begin();self.m.timeout_at=index;v=self.finish()
   self.assertEqual(len(self.m.program_writes),write)
   self.assertEqual(len(self.m.port_packets),2 if write<=55 else 6 if write==56 else 10)
   self.assertNotEqual(v[0],0);self.assertTrue(self.m.word(HEAP+16+260))
 def test_all_port_uncertainties_do_not_send_again(self):
  for n in range(1,13):
   self.setUp();self.begin();self.m.ack_timeout=n;v=self.finish()
   self.assertEqual(len(self.m.port_packets),n);self.assertEqual(v[0],20)
 def test_ignored_mode_write_preserves_restore_code(self):
  self.begin();self.m.ignore_write=56;v=self.finish();self.assertEqual(v[0],14)
  self.assertEqual(len(self.m.port_packets),6);self.assertTrue(self.m.word(HEAP+16+260))
 def test_code_guards_and_partial_patch_rollback(self):
  for write in (1,24,55):
   self.setUp();self.begin();self.m.ignore_write=write;v=self.finish()
   self.assertEqual(v[0],4);self.assertFalse(self.m.io_writes);self.assertTrue(self.m.code_matches())
 def test_cancel_during_patch_never_starts_candidate(self):
  self.begin();self.m.cancel_on_write=24;v=self.finish()
  self.assertEqual(v[0],5);self.assertFalse(self.m.io_writes);self.assertTrue(self.m.code_matches())
 def test_failed_io_restore_readback_pins_restore_code(self):
  self.begin();self.m.bad_restore_readback=True;v=self.finish()
  self.assertEqual(v[0],14);self.assertEqual(len(self.m.program_writes),56)
  self.assertEqual(len(self.m.port_packets),10);self.assertTrue(self.m.word(HEAP+16+260))
 def test_ignored_final_code_restore_never_resumes(self):
  self.begin();self.m.ignore_write=111;v=self.finish()
  self.assertEqual(v[0],4);self.assertEqual(len(self.m.port_packets),10)
  self.assertTrue(self.m.word(HEAP+16+260));self.assertEqual(self.m.ports[0x4007],0)
 def test_one_shot_does_not_repeat(self):
  self.begin();self.finish();self.m.command(1);self.m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(len(self.m.program_writes),111)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_IRQ_subset_modeled':True,'MMIO_transport_mocked':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
