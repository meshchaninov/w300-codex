"""Actual new bridge launcher with frozen HFP lifecycle, mocked route worker API."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_hf_capsule import Machine as HfMachine,Tests as HfTests,HEAP,MESSAGE,P
from build_bt_hf_route_fields import build,OUT,HF
from build_ram_loader import symbols,sha,run,FLAGS,ROOT
PCM=HEAP+0x8000
PCM_CODE=(PCM+16+224+31)&~31
class Machine(HfMachine):
 route_key=b'codex_route_1\0'
 route_magic=0x43525431
 route_code=PCM_CODE
 route_words=26
 def __init__(self,*args,descriptor):
  self.descriptor=descriptor;self.pcm_env=0;self.pcm_calls=[];self.pcm_busy=False
  super().__init__(*args)
 def install_pcm(self):
  d=self.descriptor;self.pcm_env=PCM
  self.u.mem_write(PCM,struct.pack('<5I',self.route_magic,d['CRC'],d['IMAGE_SIZE'],self.route_code,70001))
 def hook(self,u,a,size,data):
  r0=u.reg_read(UC_ARM_REG_R0);r1=u.reg_read(UC_ARM_REG_R1);result=0
  if a==0x44149d26 and bytes(u.mem_read(r1,14))==self.route_key:
   assert r0==123;result=self.pcm_env
  elif a in [self.route_code+(self.descriptor[k]&~1) for k in ('PROBE','SNAPSHOT','CANCEL')]:
   assert r0==PCM+16
   kind=next(k for k in ('PROBE','SNAPSHOT','CANCEL') if a==self.route_code+(self.descriptor[k]&~1))
   self.pcm_calls.append(kind)
   if kind=='PROBE':
    assert r1 in (0,1)
    result=-1 if self.pcm_busy else 0
    if not result:self.pcm_busy=True
   elif kind=='SNAPSHOT':u.mem_write(r1,bytes(self.route_words*4))
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
class Tests(HfTests):
 machine_type=Machine
 build_factory=staticmethod(build)
 build_dir=OUT
 @classmethod
 def setUpClass(cls):
  OUT=cls.build_dir
  cls.plan=cls.build_factory();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(HF/'worker.elf')
  fixture=OUT/'test_offsets.c';obj=OUT/'test_offsets.o';raw=OUT/'test_offsets.bin'
  fixture.write_text('#include "bt_hf_owner.h"\n#include <stddef.h>\nconst unsigned offsets[]={offsetof(BtHfOwner,audio.phase),offsetof(BtHfOwner,sco.phase),offsetof(BtHfOwner,hf.phase)};\n')
  run('arm-none-eabi-gcc',*FLAGS,'-I',str(ROOT/'native/ram'),'-c',str(fixture),'-o',str(obj))
  run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(obj),str(raw))
  cls.offsets=struct.unpack('<3I',raw.read_bytes())
 def setUp(self):self.m=self.machine_type(self.blob,dict(self.names),self.worker_names,descriptor=self.plan['route_descriptor'])
 def enable_route(self):
  self.saved_phases=[self.m.word(HEAP+16+off) for off in self.offsets]
  for off,value in zip(self.offsets,(2,2,5)):self.m.u.mem_write(HEAP+16+off,P(value))
 def disable_route(self):
  for off,value in zip(self.offsets,self.saved_phases):self.m.u.mem_write(HEAP+16+off,P(value))
 def test_requires_open_sco_and_local_audio(self):
  self.launch();m=self.m;m.install_pcm()
  self.assertEqual(m.command(61),-1);self.assertNotIn('PROBE',m.pcm_calls)
  self.enable_route()
  for off in self.offsets:
   old=m.word(HEAP+16+off);m.u.mem_write(HEAP+16+off,P(0))
   self.assertEqual(m.command(61),-1);m.u.mem_write(HEAP+16+off,P(old))
  self.assertNotIn('PROBE',m.pcm_calls)
 def test_explicit_ping_refreshes_idle_worker_without_applying(self):
  self.launch();m=self.m;m.install_pcm()
  self.assertEqual(m.command(60),0);self.assertNotIn('PROBE',m.pcm_calls)
  self.assertEqual(m.command(63),0);self.assertIn('PROBE',m.pcm_calls)
 def test_only_explicit_command61_can_trigger_probe(self):
  self.launch();m=self.m;m.install_pcm();self.enable_route()
  for command in (60,):self.assertEqual(m.command(command),0)
  for command in (20,21,23,28,32,39,40,255):self.assertEqual(m.command(command),-1)
  self.assertNotIn('PROBE',m.pcm_calls)
  self.assertEqual(m.command(61),0);self.assertEqual(m.command(61),-1)
  self.assertEqual(m.pcm_calls.count('PROBE'),2)
 def test_missing_wrong_identity_or_unstarted_owner_rejected(self):
  self.launch();m=self.m;self.enable_route();n=m.heap_allocs
  self.assertEqual(m.command(61),-1)
  for offset in (0,4,8,12,16):
   m.install_pcm();m.u.mem_write(PCM+offset,P(0));self.assertEqual(m.command(61),-1)
  self.assertFalse(m.pcm_calls);self.assertEqual(m.heap_allocs,n)
 def test_snapshot_returns_exact_worker_identity(self):
  self.launch();m=self.m;m.install_pcm();self.enable_route();self.assertEqual(m.command(60),0)
  self.assertEqual(m.word(MESSAGE+68),(m.route_words+3)*4)
  self.assertEqual(m.word(MESSAGE+72+m.route_words*4),70001)
  self.assertEqual(m.word(MESSAGE+72+(m.route_words+1)*4),m.route_code)
  self.assertEqual(m.word(MESSAGE+72+(m.route_words+2)*4),self.plan['route_descriptor']['CRC'])
 def test_stop_and_module_close_cancel_both_workers(self):
  for event in (False,True):
   self.setUp();self.listen();m=self.m;m.install_pcm();self.enable_route();m.command(61);self.disable_route()
   if event:self.assertEqual(m.event(3),0)
   else:self.assertEqual(m.command(2),0)
   self.assertIn('CANCEL',m.pcm_calls);m.pump();self.assertEqual(m.state()[7],1)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'route_worker_API_mocked':True,
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
