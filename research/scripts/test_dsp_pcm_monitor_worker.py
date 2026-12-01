"""Compiled program transaction; DSP memory/IRQ/API behavior explicitly mocked."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_dsp_pcm_quiesce import Machine as PauseMachine
from test_auc_dispatch_capsule import Tests as AucTests
from test_dsp_same_value import CONTROL,ADDRESS,DATA,HEAP,P,SLOT,ORIGINAL,RECIPE
from build_dsp_pcm_monitor_worker import build,OUT
from build_ram_loader import symbols,sha,ROOT
class Machine(PauseMachine):
 def __init__(self,*args):
  super().__init__(*args);self.pairs[0x2b7a]=0
  d=json.loads((ROOT/'research/w300-dsp-pcm-monitor-candidate.json').read_text())
  self.edits={r['word']:r for r in d['changed_pairs']}
  self.original_code={k:v for k,v in self.pairs.items() if 0x80<=k<0x200}
  self.program_writes=[];self.write_value=0;self.ignore_write=None;self.corrupt_write=None
  self.cancel_on_write=None;self.no_execution=False;self.irq_calls=0
 def hook(self,u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
  if a in (0x44149d26,0x44149d3a):
   assert r[0]==123 and bytes(u.mem_read(r[1],13))==b'codex_dsp_p4\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  if a==0x44ca5df8 and r[0]==40 and self.pairs[0x2e44]==0x10001 and self.word(HEAP+16+260):
   assert self.code_matches(True)
   if not self.no_execution:
    self.irq_calls+=1;self.pairs[0xda]=0x02010900;self.pairs[0xdc]=0x09000001
  return super().hook(u,a,size,data)
 def code_matches(self,patched=False):
  for a,old in self.original_code.items():
   expected=self.edits[a]['after'] if patched and a in self.edits else old
   if patched and a in (0xda,0xdc):continue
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
    assert self.write_value in (self.edits[word]['before'],self.edits[word]['after'])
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
 def test_patch_run_stop_restore_run_exact_original(self):
  self.begin();v=self.finish()
  self.assertEqual(v,(0,12,0x68b5b0d8,1,0x10001,0,887,(8<<16)|32))
  self.assertTrue(self.m.code_matches());self.assertEqual(self.m.irq_calls,1)
  self.assertEqual(self.m.word(HEAP+16+260),0)
  self.assertEqual(struct.unpack('<3I',self.m.u.mem_read(HEAP+16+264,12)),(0x201,0x900,0x900))
 def test_original_code_mismatch_prevents_any_native_stop_or_write(self):
  self.begin();self.m.pairs[0x90]^=1;v=self.finish()
  self.assertEqual(v[0],4);self.assertFalse(self.m.port_packets);self.assertFalse(self.m.program_writes)
 def test_stereo_guard_before_stop(self):
  self.begin();self.m.pairs[0x2b7a]=0x10000;v=self.finish()
  self.assertEqual(v[0],7);self.assertFalse(self.m.port_packets);self.assertFalse(self.m.program_writes)
 def test_ignored_patch_write_is_rolled_back_without_candidate_execution(self):
  for write in (1,8,16):
   self.setUp();self.begin();self.m.ignore_write=write;v=self.finish()
   self.assertEqual(v[0],4);self.assertTrue(self.m.code_matches());self.assertEqual(self.m.irq_calls,0)
   self.assertEqual(len(self.m.port_packets),4);self.assertEqual(self.m.word(HEAP+16+260),0)
 def test_every_partial_program_write_timeout_never_resumes(self):
  for i in range(1,17):
   self.setUp();self.begin();self.m.timeout_at=257+i;v=self.finish()
   self.assertEqual(v[0],3);self.assertEqual(len(self.m.program_writes),i)
   self.assertEqual(len(self.m.port_packets),2);self.assertEqual(self.m.pairs[0x2e44],0)
   self.assertEqual(self.m.word(HEAP+16+260),1)
 def test_each_partial_rollback_timeout_never_resumes(self):
  for i in range(1,17):
   self.setUp();self.begin();self.m.timeout_at=663+i;v=self.finish()
   self.assertEqual(v[0],3);self.assertEqual(len(self.m.program_writes),16+i)
   self.assertEqual(len(self.m.port_packets),6);self.assertEqual(self.m.pairs[0x2e44],0)
   self.assertEqual(self.m.word(HEAP+16+260),1)
 def test_failed_final_code_readback_never_resumes(self):
  self.begin();self.m.timeout_at=680;v=self.finish()
  self.assertEqual(len(self.m.port_packets),6);self.assertEqual(self.m.word(HEAP+16+260),1)
  self.assertTrue(self.m.code_matches());self.assertNotEqual(v[0],0)
 def test_foreign_code_change_pins_even_after_our_pairs_restored(self):
  self.begin();self.m.corrupt_write=8;v=self.finish()
  self.assertEqual(v[0],4);self.assertEqual(self.m.word(HEAP+16+260),1);self.assertEqual(len(self.m.port_packets),2)
 def test_cancellation_during_patch_restores_before_original_resume(self):
  for write in (1,8,16):
   self.setUp();self.begin();self.m.cancel_on_write=write;v=self.finish()
   self.assertEqual(v[0],5);self.assertTrue(self.m.code_matches());self.assertEqual(self.m.word(HEAP+16+260),0)
   self.assertEqual(len(self.m.port_packets),4);self.assertEqual(self.m.irq_calls,0)
 def test_cache_or_execution_miss_restores_but_is_not_success(self):
  self.begin();self.m.no_execution=True;v=self.finish()
  self.assertEqual(v[0],13);self.assertEqual(v[3],0);self.assertTrue(self.m.code_matches())
  self.assertEqual(self.m.word(HEAP+16+260),0)
 def test_ambiguous_native_port_does_not_issue_next_command(self):
  for n in range(1,9):
   self.setUp();self.begin();self.m.ack_timeout=n;v=self.finish()
   self.assertEqual(len(self.m.port_packets),n);self.assertEqual(v[0],20)
 def test_persistent_one_shot_budget(self):
  self.begin();self.finish();m=self.m;m.command(1);m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(len(m.program_writes),32);self.assertEqual(len(m.port_packets),8)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_IRQ_and_memory_mocked':True,'original_AUC_callback_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
