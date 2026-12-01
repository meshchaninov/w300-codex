"""Real resident DSP creation and stop, no AUC/audio/MMIO permitted by harness."""
import json,struct,unittest
from test_conversation_processes import Machine
from test_conversation_providers import API,STATE,MESSAGE
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/dsp-creation-probe'
P=ROOT/'build/conversation-providers'

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  OUT.mkdir(exist_ok=True);cls.manifest=json.loads((P/'manifest.json').read_text())
  cls.library,_=package(P/'exports.elf',230,0);cls.names=symbols(P/'exports.elf')
  cls.key=cls.manifest['providers']['dsp']['key']+'_init'
  (OUT/'creation_probe_identity.h').write_text('#define CREATION_PROBE_KEY "'+cls.key+'"\n')
  objects=[]
  for name in ('resident_provider','dsp_creation_probe'):
   obj=OUT/(name+'.o');objects.append(str(obj))
   run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_DSP_PAUSE=10','-I',str(P/'dsp'),'-I',str(OUT),
       '-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
  obj=OUT/'cpu.o';objects.append(str(obj))
  run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(obj))
  elf=OUT/'probe.elf';run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),*objects)
  cls.blob,_=package(elf,234,12);cls.probe_names=symbols(elf)
 def setUp(self):
  self.m=Machine(self.library,self.names,self.manifest);self.m.load(self.blob,self.probe_names)
  self.offsets=json.loads((ROOT/'build/dsp-bridge-session-offline/offsets.json').read_text())
 def event(self,e,data=0):return self.m.call('module_entry',API,STATE,e,data)
 def field(self,name):return self.m.word(self.m.word(STATE)+16+self.offsets[name])
 def start(self):
  self.assertEqual(self.event(1),0);self.pid=self.field('audio.pid');self.m.pump(self.pid)
  self.assertEqual(self.field('phase'),1);self.assertEqual(len(self.m.processes),1)
 def test_create_idle_worker_stop_without_native_requests(self):
  self.start();self.assertEqual(self.event(2),0)
  self.assertIn('DSP worker ready',self.m.titles)
  self.m.u.mem_write(MESSAGE,struct.pack('<I',1)+bytes(200));self.assertEqual(self.event(4,MESSAGE),0)
  self.assertEqual(self.m.word(MESSAGE+68),36)
  self.assertEqual(self.event(3),1);self.m.pump(self.pid);self.assertEqual(self.event(2),0)
  self.assertEqual(self.field('phase'),5);self.assertEqual(self.m.word(0x4c04a748),0x448fc949)
  self.assertEqual(self.m.word(MESSAGE+72+6*4),0)
 def test_erased_probe_cannot_invalidate_worker_storage_or_entry(self):
  self.start();self.event(3)
  from test_bt_native import CODE
  self.m.u.mem_write(CODE,bytes(65536));self.m.u.ctl_remove_cache(CODE,CODE+65536)
  self.m.pump(self.pid);self.assertEqual(self.field('phase'),5)
 def test_reopen_only_reuses_finished_worker(self):
  self.start();self.event(3);self.m.pump(self.pid)
  saved=self.m.word(STATE);self.m.load(self.blob,self.probe_names)
  self.assertEqual(self.event(1),0);self.assertEqual(self.m.word(STATE),saved)
  self.assertEqual(len(self.m.processes),1)
 def test_Back_before_worker_initialization_waits_for_idle_stop(self):
  self.assertEqual(self.event(1),0);pid=self.field('audio.pid')
  self.assertEqual(self.event(3),1);self.m.pump(pid)
  self.assertEqual(self.event(2),1);self.m.pump(pid)
  self.assertEqual(self.event(2),0);self.assertEqual(self.field('phase'),5)
 def test_live_foreign_audio_refused_before_allocation(self):
  count=len(self.m.allocated);self.m.u.mem_write(0x4c0495c2,b'\1')
  self.assertEqual(self.event(1),-1);self.assertEqual(len(self.m.allocated),count)
  self.assertFalse(self.m.processes)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
  sha256=sha(getattr(Tests,'blob',b'')),key=Tests.key,dsp_provider=Tests.manifest['providers']['dsp']['package_sha256'],
  hardware_tested=False),indent=2)+'\n')
 if r.wasSuccessful():(OUT/'probe.ram').write_bytes(Tests.blob)
 raise SystemExit(not r.wasSuccessful())
