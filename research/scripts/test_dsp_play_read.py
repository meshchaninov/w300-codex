"""Real resident/module execution; known player and DSP-worker interfaces mocked."""
import json,struct,unittest
from unittest.mock import patch
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_play_trace import Tests as PlaybackTests,PlayMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from audio_trace_host import rpc
from build_dsp_play_read import build,OUT,ROOT,sha

CAP=0x4c200000;CODE=CAP+256
class Machine(PlayMachine):
 def __init__(self,descriptor):
  super().__init__();self.desc=descriptor;self.reads=0;self.cancels=0;self.pending=False;self.stall=False
  self.u.mem_map(CAP,65536)
  self.u.mem_write(CAP,struct.pack('<5I',0x43504435,descriptor['CRC'],descriptor['IMAGE_SIZE'],CODE,123))
 def hook(self,u,address,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
  if address==0x44149d26 and bytes(u.mem_read(r[1],12))==b'codex_dsp_5\0':result=CAP
  elif address==(CODE+self.desc['PROBE'])&~1:
   assert r[:2]==[CAP+16,1] and self.playing
   self.reads+=1;self.pending=True;result=0
  elif address==(CODE+self.desc['CANCEL'])&~1:
   assert r[0]==CAP+16;self.cancels+=1;self.pending=False;result=0
  elif address==(CODE+self.desc['SNAPSHOT'])&~1:
   assert r[0]==CAP+16
   v=[0]*26;v[4]=1;v[15]=1
   if self.stall:v[6]=1;v[0]=1
   else:v[19]=0x4eff0602;v[21]=0x5dfb5dfb
   u.mem_write(r[1],struct.pack('<26I',*v));result=0
  else:return super().hook(u,address,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  PlaybackTests.setUpClass.__func__(cls);cls.own_meta=build()
 def setUp(self):
  self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
  self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
  self.m=m=Machine(self.own_meta['descriptor'])
  m.files[emu.REPLY]=(ROOT/'build/voice/cove-repeat/codex-reply-01.mp3').read_bytes()
  m.start();self.p=RamPhone(Adapter(m));self.p.identify();self.p.upload(1,(OUT/'probe.ram').read_bytes())
 def advance(self):
  for _ in range(400):self.m.tick()
 def result(self):return struct.unpack('<30I',rpc(self.p,1,b'\0'))
 def clean(self):
  self.assertFalse(self.m.playing);self.assertFalse(self.m.rec);self.assertEqual(self.m.volume,25)
  self.assertNotIn('REC_NEW',self.m.calls);self.assertNotIn('FWRITE',self.m.calls)
 def test_read_once_during_playback_then_restore(self):
  self.p.request(5,1);self.advance();r=self.result()
  self.assertEqual(r[0],3);self.assertEqual(r[2],0);self.assertEqual(r[3],42)
  self.assertEqual(r[23],0x4eff0602);self.assertEqual(self.m.reads,1);self.clean()
 def test_back_before_read_stops_audio(self):
  self.p.request(5,1);self.m.close();self.assertEqual(self.m.reads,0);self.clean()
 def test_stalled_worker_times_out_and_releases_audio(self):
  self.m.stall=True;self.p.request(5,1);self.advance();r=self.result()
  self.assertEqual(r[0],4);self.assertEqual(r[2],6);self.assertEqual(self.m.reads,1);self.clean()
 def test_wrong_worker_prevents_audio(self):
  self.m.u.mem_write(CAP,bytes(4))
  with self.assertRaises(RuntimeError):self.p.request(5,1)
  self.assertEqual(self.m.reads,0);self.clean()
 def test_wrong_file_prevents_audio(self):
  self.m.files[emu.REPLY]=b'wrong'
  with self.assertRaises(RuntimeError):self.p.request(5,1)
  self.assertEqual(self.m.reads,0);self.clean()

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'sha256':sha((OUT/'probe.ram').read_bytes()),'hardware_executed':False},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
