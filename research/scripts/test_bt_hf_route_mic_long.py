"""Combined native-route/DSP launcher, frozen HFP lifecycle, worker APIs mocked."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_hf_route_fields import Machine as RouteMachine,Tests as RouteTests,PCM as ROUTE
from test_bt_hf_capsule import HEAP,MESSAGE,P
from build_bt_hf_route_mic_long import build,OUT,HF
from build_ram_loader import ROOT,FLAGS,run,symbols,sha
DSP=HEAP+0xa000
DSP_CODE=(DSP+16+276+31)&~31

class Machine(RouteMachine):
 key=b'codex_dsp_p14\0'
 def __init__(self,*args,descriptor,dsp_descriptor):
  self.dsp_descriptor=dsp_descriptor;self.dsp_env=0;self.dsp_calls=[];self.dsp_busy=False
  super().__init__(*args,descriptor=descriptor)
 def install_dsp(self):
  d=self.dsp_descriptor;self.dsp_env=DSP
  self.u.mem_write(DSP,struct.pack('<5I',0x4350503a,d['CRC'],d['IMAGE_SIZE'],DSP_CODE,70002))
 def hook(self,u,a,size,data):
  r0=u.reg_read(UC_ARM_REG_R0);r1=u.reg_read(UC_ARM_REG_R1);result=0;d=self.dsp_descriptor
  if a==0x44149d26 and bytes(u.mem_read(r1,14))==self.key:
   assert r0==123;result=self.dsp_env
  elif a in [DSP_CODE+(d[k]&~1) for k in ('PROBE','SNAPSHOT','CANCEL')]:
   assert r0==DSP+16
   kind=next(k for k in ('PROBE','SNAPSHOT','CANCEL') if a==DSP_CODE+(d[k]&~1))
   self.dsp_calls.append(kind)
   if kind=='PROBE':
    assert r1==1;result=-1 if self.dsp_busy else 0
    if not result:self.dsp_busy=True
   elif kind=='SNAPSHOT':u.mem_write(r1,bytes(104))
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))

class Tests(RouteTests):
 machine_type=Machine
 build_factory=staticmethod(build)
 build_dir=OUT
 compile_extra=()
 @classmethod
 def setUpClass(cls):
  OUT=cls.build_dir
  cls.plan=cls.build_factory();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(HF/'worker.elf')
  fixture=OUT/'test_offsets.c';obj=OUT/'test_offsets.o';raw=OUT/'test_offsets.bin'
  fixture.write_text('#include "bt_hf_owner.h"\n#include "route_owner.h"\n#include <stddef.h>\nconst unsigned offsets[]={offsetof(BtHfOwner,audio.phase),offsetof(BtHfOwner,sco.phase),offsetof(BtHfOwner,hf.phase),offsetof(RouteOwner,phase),offsetof(RouteOwner,held)};\n')
  run('arm-none-eabi-gcc',*FLAGS,*cls.compile_extra,'-I',str(ROOT/'native/ram'),'-c',str(fixture),'-o',str(obj))
  run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(obj),str(raw))
  offsets=struct.unpack('<5I',raw.read_bytes());cls.offsets=offsets[:3];cls.route_offsets=offsets[3:]
 def setUp(self):
  self.m=self.machine_type(self.blob,dict(self.names),self.worker_names,descriptor=self.plan['route_descriptor'],dsp_descriptor=self.plan['pcm_descriptor'])
 def ready(self):
  m=self.m;m.install_pcm()
  m.u.mem_write(ROUTE+16+4,P(1)) # Public owner prefix: busy
  for off,value in zip(self.route_offsets,(2,1)):m.u.mem_write(ROUTE+16+off,P(value))
  for addr,value in ((0x4c0495c2,1),(0x4c0489e9+184,0x90),(0x4c0489e9+205,0x56)):
   m.u.mem_write(addr,bytes([value]))
 def test_DSP_requires_applied_native_route(self):
  self.launch();m=self.m;m.install_dsp()
  self.assertEqual(m.command(18),-1);self.assertNotIn('PROBE',m.dsp_calls)
  self.ready();self.assertEqual(m.command(18),0);self.assertEqual(m.command(18),-1)
 def test_DSP_owner_identity_and_snapshot(self):
  self.launch();m=self.m;self.ready()
  self.assertEqual(m.command(19),-1)
  for offset in (0,4,8,12,16):
   m.install_dsp();m.u.mem_write(DSP+offset,P(0));self.assertEqual(m.command(18),-1)
  m.install_dsp();self.assertEqual(m.command(19),0)
  self.assertEqual(m.word(MESSAGE+68),128);self.assertEqual(m.word(MESSAGE+72+26*4),70002)
  self.assertNotIn('PROBE',m.dsp_calls)
 def test_stop_cancels_all_three_workers(self):
  self.listen();m=self.m;self.ready();m.install_dsp();self.assertEqual(m.command(18),0)
  self.assertEqual(m.event(3),0);self.assertIn('CANCEL',m.dsp_calls);self.assertIn('CANCEL',m.pcm_calls)
  m.pump();self.assertEqual(m.state()[7],1)
 def test_inactive_or_changed_codec_refuses_DSP(self):
  self.launch();m=self.m;m.install_dsp();self.ready()
  for addr in (0x4c0495c2,0x4c0489e9+184,0x4c0489e9+205):
   old=bytes(m.u.mem_read(addr,1));m.u.mem_write(addr,b'\0')
   self.assertEqual(m.command(18),-1);m.u.mem_write(addr,old)
  self.assertNotIn('PROBE',m.dsp_calls)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
  hardware_executed=False,route_and_DSP_API_mocked=True,launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
