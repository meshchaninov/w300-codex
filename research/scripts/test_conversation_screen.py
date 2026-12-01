"""Native GUI + all four real ARM providers through the modeled call lifecycle."""
import json,struct,unittest
from test_conversation_call import Machine as CallMachine,Tests as CallTests
from test_conversation_providers import API,STATE,MESSAGE
from test_bt_native import CODE,P
from build_conversation_screen import build,OUT
from build_conversation_providers import build as providers

class Machine(CallMachine):
 def __init__(self,library,names,manifest,screen,screen_names):
  super().__init__(library,names,manifest)
  self.load(screen,screen_names)
 def event(self,event,data=0):return self.call('module_entry',API,STATE,event,data)
 def start(self):
  assert self.event(1)==0
  session=self.word(STATE);assert session
  self.owner=session+16
  self.create,self.request=struct.unpack('<2I',self.u.mem_read(session+8,8))
  if self.field('phase')==11:
   self.pump(self.field('pid'),1);self.pump(self.field('hf.pid'))
   self.pump(self.field('pid'),1);self.pump(self.field('dsp.audio.pid'));self.pump(self.field('route.pid'))
   self.pump(self.field('pid'),1)
  else:self.pump(self.field('pid'))

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.screen,cls.screen_names,cls.plan=build()
  cls.library,cls.names,cls.manifest=providers()
 def setUp(self):self.m=Machine(self.library,self.names,self.manifest,self.screen,self.screen_names)
 check_done=CallTests.check_done
 def test_screen_starts_call_heartbeats_and_Back_waits_for_cleanup(self):
  m=self.m;m.talk()
  for _ in range(12):
   self.assertEqual(m.event(2),0);m.pump(m.field('pid'),5);m.pump(m.field('dsp.audio.pid'),5)
  self.assertIn('Codex voice call',m.titles)
  self.assertEqual(m.event(3),1);self.assertEqual(m.field('stop_requested'),1)
  self.assertEqual(m.event(2),1)
  m.finish();self.check_done()
  self.assertEqual(m.event(2),0);self.assertEqual(m.titles[-1],'Call ended')
 def test_USB_status_and_unknown_command_does_not_mutate(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+bytes(200))
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),48)
  self.assertEqual(m.word(MESSAGE+72+8),6)
  m.u.mem_write(MESSAGE+4,b'\x0a');before=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),-1);self.assertEqual(len(m.events),before)
  m.finish();self.check_done()
 def test_first_stop_snapshot_is_cached_and_read_only(self):
  m=self.m;m.talk();table=bytes(range(200));m.u.mem_write(0x4c0494f8,table)
  self.assertEqual(m.event(3),1)
  m.pump(m.field('pid'),1)
  m.u.mem_write(MESSAGE,P(1)+b'\x05'+bytes(199))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),32)
  values=struct.unpack('<8I',m.u.mem_read(MESSAGE+72,32))
  self.assertEqual(values[0:2],(1,6));self.assertEqual(values[5],1)
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events)
  m.u.mem_write(0x4c0494f8,bytes(200))
  for command,offset in ((6,0),(7,100)):
   m.u.mem_write(MESSAGE,P(1)+bytes([command])+bytes(199))
   self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),100)
   self.assertEqual(bytes(m.u.mem_read(MESSAGE+72,100)),table[offset:offset+100])
   self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
   self.assertEqual(len(m.events),events)
  m.finish();self.check_done()
 def test_shared_audio_diagnostics_are_read_only(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+b'\x09'+bytes(199))
  m.u.mem_write(m.owner+m.offsets['shared_audio'],struct.pack('<8I',2,40,0,30,2,0,1,2))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),32)
  self.assertEqual(struct.unpack('<8I',m.u.mem_read(MESSAGE+72,32)),(2,40,0,30,2,0,1,2))
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events);m.finish();self.check_done()
 def test_DTE_diagnostics_are_read_only_and_bounded(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+b'\x02'+bytes(199))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),64)
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events)
  m.finish();self.check_done()
 def test_fixed_stock_process_identity_validates_generation_before_name_read(self):
  m=self.m;m.talk();m.u.mem_map(0x4c0b6000,4096);m.u.mem_map(0x4c100000,8192)
  m.u.mem_write(0x4c0b60c0,P(0x4c100000));m.u.mem_write(0x4c100000+226*4,P(0x4c101000))
  m.u.mem_write(0x4c101000,struct.pack('<3H',0x5718,0,1))
  m.u.mem_write(0x4c101040,P(0x4c101100));m.u.mem_write(0x4c101100,b'SyntheticAudioClient\0')
  m.u.mem_write(MESSAGE,P(1)+b'\x08'+bytes(199))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),64)
  self.assertEqual(struct.unpack('<4I',m.u.mem_read(MESSAGE+72,16)),(65762,1,0x4c101000,0x4c101100))
  self.assertEqual(bytes(m.u.mem_read(MESSAGE+88,48)).split(b'\0',1)[0],b'SyntheticAudioClient')
  m.u.mem_write(0x4c101004,b'\2\0');m.u.mem_write(0x4c101040,P(0x80000000))
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+76),0)
  self.assertEqual(bytes(m.u.mem_read(MESSAGE+88,48)),bytes(48))
  m.u.mem_write(0x4c0b60c0,P(1));self.assertEqual(m.event(4,MESSAGE),0)
  self.assertEqual(m.word(MESSAGE+76),0)
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events);m.finish();self.check_done()
 def test_DSP_diagnostics_are_cached_read_only_and_bounded(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+b'\x03'+bytes(199))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),128)
  values=struct.unpack('<32I',m.u.mem_read(MESSAGE+72,128))
  self.assertEqual(values[0],m.field('dsp.phase'))
  self.assertEqual(values[1],0)
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events)
  m.finish();self.check_done()
 def test_native_path_flags_are_read_only_without_hardware_calls(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+b'\x04'+bytes(199))
  before=bytes(m.u.mem_read(m.owner,m.offsets['size']));events=len(m.events)
  self.assertEqual(m.event(4,MESSAGE),0);self.assertEqual(m.word(MESSAGE+68),128)
  values=struct.unpack('<32I',m.u.mem_read(MESSAGE+72,128))
  self.assertEqual(values[0],6);self.assertEqual(values[18],1)
  self.assertEqual(values[21:28],(0,0,255,255,255,1,1))
  self.assertEqual(bytes(m.u.mem_read(m.owner,m.offsets['size'])),before)
  self.assertEqual(len(m.events),events)
  m.finish();self.check_done()
 def test_Mac_stop_keeps_status_available_until_verified_cleanup(self):
  m=self.m;m.talk();m.u.mem_write(MESSAGE,P(1)+b'\x01'+bytes(199))
  self.assertEqual(m.event(4,MESSAGE),0)
  self.assertEqual(m.word(MESSAGE+72+4),1)
  self.assertEqual(m.field('stop_requested'),1)
  self.assertEqual(m.event(2),1)
  m.finish();self.check_done()
  m.u.mem_write(MESSAGE+4,b'\x00')
  self.assertEqual(m.event(4,MESSAGE),0)
  self.assertEqual(m.word(MESSAGE+72+8),11)
  self.assertEqual(m.event(2),0);self.assertEqual(m.titles[-1],'Call ended')
  self.assertEqual(m.event(3),0);self.check_done()
 def test_duplicate_start_and_reopened_module_cannot_spawn_second_session(self):
  m=self.m;m.talk();created=len(m.processes);allocated=len(m.allocated)
  self.assertEqual(m.event(1),0);self.assertEqual(len(m.processes),created)
  # A new GUI has zero module state, but the persistent session still exists.
  m.u.mem_write(STATE,bytes(16));self.assertEqual(m.event(1),-1)
  self.assertEqual(len(m.processes),created);self.assertEqual(len(m.allocated),allocated)
  m.finish();self.check_done()
 def test_missing_provider_prevents_process_creation_and_frees_unpublished_state(self):
  m=self.m;m.env.pop(self.manifest['providers']['route']['key'].encode())
  before=len(m.allocated);self.assertEqual(m.event(1),-1)
  self.assertFalse(m.processes);self.assertEqual(len(m.allocated),before+1)
  self.assertEqual(m.freed,[m.allocated[-1][0]])
  self.assertNotIn(self.plan['key'].encode(),m.env)
 def test_Back_then_reopen_starts_second_call_without_new_allocations(self):
  m=self.m;m.talk();self.assertEqual(m.event(3),1);m.finish();self.check_done();self.assertEqual(m.event(2),0)
  pids=list(m.processes);allocs=len(m.allocated);session=m.word(STATE)
  m.u.mem_write(STATE,bytes(16));m.talk()
  self.assertEqual(m.word(STATE),session);self.assertEqual(list(m.processes),pids)
  self.assertEqual(len(m.allocated),allocs);self.assertEqual(m.event(2),0)
  m.finish();self.check_done(2)
 def test_pinned_cleanup_never_publishes_stop_complete(self):
  m=self.m;m.talk();self.assertEqual(m.event(3),1)
  m.u.mem_write(m.owner+m.offsets['phase'],P(12));m.u.mem_write(m.owner+m.offsets['error'],P(4))
  self.assertEqual(m.event(2),1)
  self.assertEqual(m.titles[-1],'Audio cleanup held')
  self.assertEqual(m.event(3),1)
 def test_stock_audio_events_cannot_finish_pending_Back(self):
  m=self.m;m.talk();self.assertEqual(m.event(3),1)
  for event in (0x37b3,0x37b0,0x37ac,0x37ab):
   self.assertEqual(m.event(event),1)
  m.finish();self.check_done()
  for event in (0x37b3,0x37b0,0x37ac,0x37ab):
   self.assertEqual(m.event(event),0)
 def test_reopen_revalidates_persistent_export_addresses(self):
  m=self.m;m.talk();m.finish();session=m.word(STATE)
  m.u.mem_write(session+12,P(m.word(session+12)+2));m.u.mem_write(STATE,bytes(16))
  self.assertEqual(m.event(1),-1);self.assertEqual(m.field('phase'),11)
  self.assertEqual(m.field('restart_requested'),0);self.assertEqual(len(m.processes),4)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
   screen_sha256=Tests.plan['sha256'],provider_packages=Tests.plan['provider_packages'],
   actual_ARM_screen_and_providers=True,hardware_executed=False,single_use_per_boot=False,
   modeled=['OSE scheduling','native Bluetooth events','codec state','DSP MMIO and instruction subset']),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
