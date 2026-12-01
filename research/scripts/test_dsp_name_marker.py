"""Compiled paused DSP name marker, simulated bus placement/response failures."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_dsp_pcm_quiesce import Machine as PauseMachine
from test_auc_dispatch_capsule import Tests as AucTests
from test_dsp_same_value import CONTROL,ADDRESS,DATA,HEAP,P,SLOT,ORIGINAL,RECIPE
from build_dsp_name_marker import build,OUT
from build_ram_loader import symbols,sha,ROOT
class Machine(PauseMachine):
 def __init__(self,*args):
  super().__init__(*args)
  raw=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes()
  for i in range(20):
   a,b=struct.unpack_from('<HH',raw,0xb1b8*2+4*i);self.pairs[0xb1b8+2*i]=(a<<16)|b
  self.original_names={k:v for k,v in self.pairs.items() if 0xb1b8<=k<0xb1e0}
  self.marker_writes=[];self.write_value=0;self.placement_shift=0;self.ignore_write=None
  self.corrupt_write=False;self.cancel_after_write=False
 def hook(self,u,a,size,data):
  if a in (0x44149d26,0x44149d3a):
   bid=u.reg_read(UC_ARM_REG_R0);key=u.reg_read(UC_ARM_REG_R1);value=u.reg_read(UC_ARM_REG_R2)
   assert bid==123 and bytes(u.mem_read(key,13))==b'codex_dsp_p3\0'
   result=self.env
   if a==0x44149d3a:self.env=value;result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)
 def mmio_write(self,u,access,a,size,value,data):
  assert self.in_auc and size==4 and a in (CONTROL,ADDRESS,DATA)
  self.mmio.append((a,value))
  if a==ADDRESS:
   assert not self.pending and (value in self.pairs or value==0xb1c5);self.current_word=value
  elif a==DATA:
   assert self.current_word==0xb1c5 and not self.pending;self.write_value=value
  else:
   assert not self.pending and value in (1,2)
   if value==1:
    assert self.current_word==0xb1c5
    assert self.pairs[0x2e42]==0 and self.pairs[0x2e44]==0
    assert self.word(HEAP+16+256)==len(self.marker_writes)+1
    self.marker_writes.append(self.write_value)
    if len(self.marker_writes)!=self.ignore_write:
     start=0xb1c4+self.placement_shift
     for w,v in ((start,self.write_value>>16),(start+1,self.write_value&65535)):
      assert 0xb1b8<=w<0xb1e0
      old=self.pairs[w&~1];self.pairs[w&~1]=(old&0xffff0000)|v if w&1 else (v<<16)|(old&65535)
    if self.corrupt_write:self.pairs[0xb1b8]^=1
    if self.cancel_after_write:u.mem_write(HEAP+24,P(1))
   self.commands.append((value,self.current_word));self.pending=True;self.waits=0
class Tests(AucTests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes();cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
 def finish(self):
  self.m.execute_request();self.m.reply();self.assertEqual(self.m.word(SLOT),ORIGINAL)
  return self.m.state()[16:24]
 def details(self):return struct.unpack('<3I',self.m.u.mem_read(HEAP+16+256,12))
 def test_changed_name_observed_restored_and_ports_resumed(self):
  self.begin();v=self.finish();self.assertEqual(v,(0,6,0x68b5b0d8,0,0x10001,0,703,4))
  self.assertEqual(self.m.marker_writes,[0x00510063,0x00500063]);self.assertEqual(self.details(),(2,4,12))
  self.assertTrue(all(self.m.pairs[k]==v for k,v in self.m.original_names.items()))
 def test_one_pair_change_and_restore_only_no_repeat(self):
  self.begin();self.finish();m=self.m;m.command(1);m.pump();v=self.finish()
  self.assertEqual(v[0],8);self.assertEqual(len(m.marker_writes),2)
 def test_all_initial_name_pairs_guarded(self):
  for i in range(20):
   self.setUp();self.begin();self.m.pairs[0xb1b8+2*i]^=1;v=self.finish()
   self.assertEqual(v[0],4);self.assertFalse(self.m.marker_writes);self.assertEqual(v[4],0x10001)
 def test_unexpected_aligned_or_odd_placement_exactly_rolled_back(self):
  for shift in (-4,-2,-1,1,2,4):
   self.setUp();self.begin();self.m.placement_shift=shift;v=self.finish()
   self.assertEqual(v[0],12);self.assertEqual(self.details(),(2,4,12+shift))
   self.assertTrue(all(self.m.pairs[k]==v for k,v in self.m.original_names.items()))
 def test_no_effect_is_failure_not_confirmed_changed_write(self):
  self.begin();self.m.ignore_write=1;v=self.finish()
  self.assertEqual(v[0],10);self.assertEqual(self.details()[:2],(1,1));self.assertEqual(v[4],0x10001)
 def test_nonlocal_change_no_speculative_rollback(self):
  self.begin();self.m.corrupt_write=True;v=self.finish()
  self.assertEqual(v[0],10);self.assertEqual(self.details()[:2],(1,1))
 def test_failed_restore_reported_as_failure(self):
  self.begin();self.m.ignore_write=2;v=self.finish()
  self.assertEqual(v[0],11);self.assertEqual(self.details()[:2],(2,3))
 def test_cancel_after_write_still_restores_before_resume(self):
  self.begin();self.m.cancel_after_write=True;v=self.finish()
  self.assertEqual(v[0],0);self.assertEqual(self.details(),(2,4,12))
 def test_bounded_timeouts_before_write_during_write_and_readback(self):
  for index,writes in ((435,0),(454,0),(455,1),(456,1),(475,1),(476,2),(477,2),(496,2),(500,2),(703,2)):
   self.setUp();self.begin();self.m.timeout_at=index;v=self.finish()
   self.assertIn(v[0],(1,3));self.assertEqual(len(self.m.marker_writes),writes)
   self.assertEqual(len(self.m.port_packets),4)
 def test_gate_refuses_changed_accessory_bt_path_or_callback(self):
  for a,value in ((0x4c04a738,b'\1'),(0x4c0495db,b'\1'),(SLOT,P(1)),(SLOT+4,P(1))):
   self.setUp();self.launch();m=self.m;m.u.mem_write(a,value);m.command(1);m.pump()
   self.assertEqual(m.state()[2],1);self.assertFalse(m.auc_requests)
 def test_extended_snapshot_reports_durable_marker_state(self):
  from test_bt_chip_capsule import MESSAGE
  self.begin();self.finish();self.assertEqual(self.m.command(0),0)
  self.assertEqual(self.m.word(MESSAGE+68),128)
  self.assertEqual(struct.unpack('<3I',self.m.u.mem_read(MESSAGE+72+29*4,12)),(2,4,12))
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_bus_placement_simulated':True,'original_AUC_callback_executed':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
