"""Actual new bridge launcher with frozen HFP lifecycle, mocked DSP worker API."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_hf_capsule import Machine as HfMachine,Tests as HfTests,HEAP,MESSAGE,P
from build_bt_hf_dsp_name_marker import build,OUT,HF
from build_ram_loader import symbols,sha
PCM=HEAP+0x8000
PCM_CODE=(PCM+16+268+31)&~31
class Machine(HfMachine):
 def __init__(self,*args,descriptor):
  self.descriptor=descriptor;self.pcm_env=0;self.pcm_calls=[];self.pcm_busy=False
  super().__init__(*args)
 def install_pcm(self):
  d=self.descriptor;self.pcm_env=PCM
  self.u.mem_write(PCM,struct.pack('<5I',0x43505033,d['CRC'],d['IMAGE_SIZE'],PCM_CODE,70001))
 def hook(self,u,a,size,data):
  r0=u.reg_read(UC_ARM_REG_R0);r1=u.reg_read(UC_ARM_REG_R1);result=0
  if a==0x44149d26 and bytes(u.mem_read(r1,13))==b'codex_dsp_p3\0':
   assert r0==123;result=self.pcm_env
  elif a in [PCM_CODE+(self.descriptor[k]&~1) for k in ('PROBE','SNAPSHOT','CANCEL')]:
   assert r0==PCM+16
   kind=next(k for k in ('PROBE','SNAPSHOT','CANCEL') if a==PCM_CODE+(self.descriptor[k]&~1))
   self.pcm_calls.append(kind)
   if kind=='PROBE':
    assert r1==1
    result=-1 if self.pcm_busy else 0
    if not result:self.pcm_busy=True
   elif kind=='SNAPSHOT':u.mem_write(r1,struct.pack('<26I',*([0]*26)))
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
class Tests(HfTests):
 @classmethod
 def setUpClass(cls):
  cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(HF/'worker.elf')
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names,descriptor=self.plan['pcm_descriptor'])
 def test_only_explicit_command18_can_trigger_probe(self):
  self.launch();m=self.m;m.install_pcm()
  for command in (19,):self.assertEqual(m.command(command),0)
  for command in (20,21,23,28,32,39,40,255):self.assertEqual(m.command(command),-1)
  self.assertNotIn('PROBE',m.pcm_calls)
  self.assertEqual(m.command(18),0);self.assertEqual(m.command(18),-1)
  self.assertEqual(m.pcm_calls.count('PROBE'),2)
 def test_missing_wrong_identity_or_unstarted_owner_rejected(self):
  self.launch();m=self.m;n=m.heap_allocs
  self.assertEqual(m.command(18),-1)
  for offset in (0,4,8,12,16):
   m.install_pcm();m.u.mem_write(PCM+offset,P(0));self.assertEqual(m.command(18),-1)
  self.assertFalse(m.pcm_calls);self.assertEqual(m.heap_allocs,n)
 def test_snapshot_returns_exact_worker_identity(self):
  self.launch();m=self.m;m.install_pcm();self.assertEqual(m.command(19),0)
  self.assertEqual(m.word(MESSAGE+68),128)
  self.assertEqual(m.word(MESSAGE+72+26*4),70001)
  self.assertEqual(m.word(MESSAGE+72+27*4),PCM_CODE)
  self.assertEqual(m.word(MESSAGE+72+28*4),self.plan['pcm_descriptor']['CRC'])
 def test_snapshot_exposes_persistent_write_and_rollback_state(self):
  self.launch();m=self.m;m.install_pcm()
  m.u.mem_write(PCM+16+256,struct.pack('<3I',2,4,12));self.assertEqual(m.command(19),0)
  self.assertEqual(struct.unpack('<3I',m.u.mem_read(MESSAGE+72+29*4,12)),(2,4,12))
 def test_stop_and_module_close_cancel_both_workers(self):
  for event in (False,True):
   self.setUp();self.listen();m=self.m;m.install_pcm();m.command(18)
   if event:self.assertEqual(m.event(3),0)
   else:self.assertEqual(m.command(2),0)
   self.assertIn('CANCEL',m.pcm_calls);m.pump();self.assertEqual(m.state()[7],1)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'DSP_worker_API_mocked':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
