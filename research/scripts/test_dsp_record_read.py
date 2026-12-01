"""Real resident/module recording lifecycle; native audio and DSP API mocked."""
import json,struct,unittest
from unittest.mock import patch
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_play_trace import Tests as PlaybackTests,PlayMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from audio_trace_host import rpc
from build_dsp_record_read import build,OUT,sha
CAP=0x4c200000;CODE=CAP+256
TARGETS=(0x80,0xaf16,0xb10c,0x9e4f)
class Machine(PlayMachine):
 def __init__(self,descriptor):
  super().__init__();self.desc=descriptor;self.reads=[];self.cancels=0;self.pending_read=False
  self.generation=0;self.stall=False;self.stale=False;self.bad_sample=False
  self.u.mem_map(CAP,65536)
  self.u.mem_write(CAP,struct.pack('<5I',0x43504436,descriptor['CRC'],descriptor['IMAGE_SIZE'],CODE,123))
 def hook(self,u,address,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
  if address==0x44149d26 and bytes(u.mem_read(r[1],12))==b'codex_dsp_6\0':result=CAP
  elif address==(CODE+self.desc['PROBE'])&~1:
   assert r[0]==CAP+16 and 1<=r[1]<=4 and self.recording and not self.pending_read
   self.reads.append(r[1]);self.pending_read=True;self.generation+=1
   u.mem_write(CAP+16+12,struct.pack('<I',self.generation));result=0
  elif address==(CODE+self.desc['CANCEL'])&~1:
   assert r[0]==CAP+16;self.cancels+=1;self.pending_read=False;result=0
  elif address==(CODE+self.desc['SNAPSHOT'])&~1:
   assert r[0]==CAP+16 and self.recording
   v=[0]*26;v[1]=0x43590000+self.generation-int(self.stale);v[4]=1;v[11]=1
   v[14]=v[25]=9876;v[15]=1;v[19]=0x4eff0602;v[21]=0x5dfb5dfb
   v[23]=TARGETS[self.reads[-1]-1];v[24]=0x448fc949
   if self.stall:v[6]=1;v[0]=1
   elif self.bad_sample:v[16]=3;self.pending_read=False
   elif not self.stale:self.pending_read=False
   u.mem_write(r[1],struct.pack('<26I',*v));result=0
  else:return super().hook(u,address,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):PlaybackTests.setUpClass.__func__(cls);cls.own_meta=build()
 def setUp(self):
  self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
  self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
  self.m=m=Machine(self.own_meta['descriptor']);m.start();self.p=RamPhone(Adapter(m));self.p.identify()
  self.p.upload(1,(OUT/'probe.ram').read_bytes())
 def acquired(self):
  m=self.m;m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ac,16));m.call('acquired_event',emu.SCRATCH,emu.APP)
 def stopped(self):
  m=self.m;m.files[emu.INPUT]=b'#!AMR\n'+(b'\x3c'+bytes(31))*150;m.pending=False;m.recording=False
  m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ab,3));m.call('stopped_event',emu.SCRATCH,emu.APP)
 def ticks(self,n):
  for _ in range(n):self.m.tick()
 def status(self):return struct.unpack('<8I',rpc(self.p,1,b'\0'))
 def clean(self):
  m=self.m;self.assertFalse(m.rec);self.assertFalse(m.session);self.assertFalse(m.playing)
  self.assertFalse(m.pending);self.assertFalse(m.recording);self.assertEqual(m.volume,25)
  self.assertNotIn('PLAY',m.calls)
 def test_four_fresh_samples_before_acknowledged_stop(self):
  self.p.request(5,1);self.acquired();self.ticks(130)
  self.assertEqual(self.m.reads,[1,2,3,4]);self.assertTrue(self.m.pending)
  self.assertTrue(self.m.session);self.assertNotIn('REC_END',self.m.calls)
  self.stopped();r=self.status();self.assertEqual(r[:5],(4,3000,0,4,0));self.assertEqual(r[6],4806)
  for index in range(1,5):
   row=struct.unpack('<30I',rpc(self.p,1,bytes([index])))
   self.assertEqual(row[:2],(index,TARGETS[index-1]));self.assertEqual(row[5],0x43590000+index)
  self.clean();self.p.stop(1);self.p.upload(1,(emu.OUT/'voice.ram').read_bytes())
  self.assertEqual(self.p.state()['tag'],100)
 def test_Back_during_acquisition_waits_for_native_event(self):
  self.p.request(5,1);self.p.request(6,1);self.assertEqual(self.p.state()['mode'],3)
  self.acquired();self.assertEqual(self.p.state()['mode'],1);self.assertFalse(self.m.reads);self.clean()
 def test_Back_during_recording_drains_before_replacing_module(self):
  self.p.request(5,1);self.acquired();self.ticks(40);self.p.request(6,1)
  self.assertEqual(self.p.state()['mode'],3);self.assertTrue(self.m.pending)
  self.assertNotIn('REC_END',self.m.calls);self.stopped()
  self.assertEqual(self.p.state()['mode'],1);self.assertGreater(self.m.cancels,0);self.clean()
 def test_stalled_DSP_read_is_not_reissued(self):
  self.m.stall=True;self.p.request(5,1);self.acquired();self.ticks(330)
  self.assertEqual(self.m.reads,[1]);self.assertTrue(self.m.pending);self.stopped()
  self.assertEqual(self.status()[:5],(5,8000,6,0,0));self.clean()
 def test_stale_generation_never_counts_as_sample(self):
  self.m.stale=True;self.p.request(5,1);self.acquired();self.ticks(330);self.stopped()
  self.assertEqual(self.status()[2:4],(6,0));self.assertEqual(self.m.reads,[1]);self.clean()
 def test_read_error_stops_recorder_and_has_no_valid_sample(self):
  self.m.bad_sample=True;self.p.request(5,1);self.acquired();self.ticks(60);self.stopped()
  self.assertEqual(self.status()[2:4],(5,0));self.clean()
 def test_missing_stop_ACK_keeps_session_owned(self):
  self.p.request(5,1);self.acquired();self.ticks(400)
  self.assertEqual(self.status()[0],3);self.assertTrue(self.m.session);self.assertTrue(self.m.pending)
  self.assertNotIn('REC_END',self.m.calls);self.stopped();self.assertEqual(self.status()[0],4);self.clean()
 def test_record_ACK_does_not_finish_while_DSP_callback_is_owned(self):
  self.p.request(5,1);self.acquired();self.ticks(130)
  self.m.u.mem_write(CAP+16+4,struct.pack('<I',1))
  self.stopped();self.assertEqual(self.status()[0],3);self.clean()
  self.m.u.mem_write(CAP+16+4,bytes(4));self.ticks(10)
  self.assertEqual(self.status()[0],4)
 def test_natural_early_stop_reports_incomplete_samples(self):
  self.p.request(5,1);self.acquired();self.ticks(20);self.stopped()
  self.assertEqual(self.status()[2:4],(7,0));self.clean()
 def test_wrong_worker_prevents_microphone(self):
  self.m.u.mem_write(CAP,bytes(4))
  with self.assertRaises(RuntimeError):self.p.request(5,1)
  self.assertNotIn('REC_NEW',self.m.calls);self.clean()
 def test_invalid_or_not_yet_available_sample_rejected(self):
  self.p.request(5,1)
  for command in (1,4,5,255):
   with self.assertRaises(RuntimeError):rpc(self.p,1,bytes([command]))
  self.assertFalse(self.m.reads);self.p.request(6,1);self.acquired();self.clean()
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'sha256':sha((OUT/'probe.ram').read_bytes()),'hardware_executed':False,'recorder_and_DSP_API_mocked':True},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
