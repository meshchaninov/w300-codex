"""Read-only ARM postmortem, independent of and never rebuilding the call bundle."""
import json,struct,unittest
from test_conversation_providers import Machine as ProviderMachine,API,MESSAGE
from test_bt_native import DATA
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/conversation-postmortem'
SESSION=0x4d080000
STATE=DATA+0x800  # 260-byte snapshot must not overlap the RPC message.

class Machine(ProviderMachine):
 def hook(self,u,address,size,data):
  if address in (0x44149d3a,0x453dc168,0x453dce9c,0x441419ec,0x441419e0,0x44141a1c,0x120004):
   raise AssertionError('Postmortem attempted a mutation '+hex(address))
  return super().hook(u,address,size,data)

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  OUT.mkdir(exist_ok=True)
  cls.plan=json.loads((ROOT/'build/conversation-screen/plan.json').read_text())
  cls.offsets=json.loads((ROOT/'build/conversation-owner-offline/offsets.json').read_text())
  obj=OUT/'postmortem.o';elf=OUT/'postmortem.elf'
  run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_HF_CLOSE_BARRIER','-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE',
      '-I',str(ROOT/'build/conversation-screen'),'-c',str(ROOT/'native/ram/conversation_postmortem.c'),'-o',str(obj))
  run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
  cls.blob,cls.meta=package(elf,233,260);cls.names=symbols(elf)
 def setUp(self):
  self.m=Machine(self.blob,self.names);self.owner=SESSION+16
  self.m.env[self.plan['key'].encode()]=SESSION
  self.m.u.mem_write(SESSION,struct.pack('<4I',0x43564331,self.offsets['size']+16,0,0)+bytes(self.offsets['size']))
  self.field('ui_pid',0x777);self.field('phase',11)
 def field(self,key,value):self.m.u.mem_write(self.owner+self.offsets[key],struct.pack('<I',value))
 def event(self,e,data=0):return self.m.call('module_entry',API,STATE,e,data)
 def test_completed_snapshot_without_any_session_mutation(self):
  values=(11,4,2,1,0,2,5,2)
  self.m.u.mem_write(self.owner+self.offsets['stop_snapshot'],struct.pack('<8I',*values))
  dsp_offsets=json.loads((ROOT/'build/dsp-bridge-session-offline/offsets.json').read_text())
  self.m.u.mem_write(self.owner+self.offsets['dsp']+dsp_offsets['idle_ticks'],struct.pack('<I',77))
  before=bytes(self.m.u.mem_read(SESSION,self.offsets['size']+16))
  self.assertEqual(self.event(1),0)
  self.m.u.mem_write(MESSAGE,struct.pack('<I',1)+bytes(200))
  self.assertEqual(self.event(4,MESSAGE),0)
  self.assertEqual(self.m.word(MESSAGE+68),128)
  self.assertEqual(struct.unpack('<8I',self.m.u.mem_read(MESSAGE+72,32)),values)
  self.m.u.mem_write(MESSAGE+4,b'\1')
  self.assertEqual(self.event(4,MESSAGE),0)
  self.assertEqual(self.m.word(MESSAGE+68),128)
  self.assertEqual(self.m.word(MESSAGE+72+31*4),77)
  self.assertEqual(self.event(3),0)
  self.assertEqual(bytes(self.m.u.mem_read(SESSION,len(before))),before)
  self.assertFalse(self.m.allocated or self.m.freed or self.m.set_attempts)
 def test_active_or_foreign_or_busy_session_rejected(self):
  for key,value in (('phase',6),('ui_pid',123),('restart_requested',1),('hf.busy',1),('route.held',1),('dsp.pending',1)):
   with self.subTest(key=key):
    self.setUp();self.field(key,value);self.assertEqual(self.event(1),-1)
 def test_malformed_session_pointer_header_and_message_rejected(self):
  for pointer in (0,1,0x4c000001,0x4e000000):
   self.m.env[self.plan['key'].encode()]=pointer;self.assertEqual(self.event(1),-1)
  for off in (0,4):
   self.setUp();self.m.u.mem_write(SESSION+off,bytes(4));self.assertEqual(self.event(1),-1)
  self.setUp();self.assertEqual(self.event(1),0)
  self.m.u.mem_write(MESSAGE,struct.pack('<I',1)+b'\2'+bytes(199))
  self.assertEqual(self.event(4,MESSAGE),-1)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 report=dict(passed=r.wasSuccessful(),tests=r.testsRun,hardware_access=False,
             key=Tests.plan['key'],sha256=sha(Tests.blob),state_bytes=260,tag=233)
 (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
 if r.wasSuccessful():(OUT/'postmortem.ram').write_bytes(Tests.blob)
 raise SystemExit(not r.wasSuccessful())
