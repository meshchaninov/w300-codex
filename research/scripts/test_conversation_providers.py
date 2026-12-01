"""Run actual ARM code-only provisioners and export resolver.

Original firmware is mapped read-only. Allocation, environment publication,
cache calls and GUI titles are modeled. Worker/audio execution is forbidden.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_SP
from test_bt_native import NativeMachine,CODE,DATA,STOP,STACK,P,REGS
from build_ram_loader import symbols,sha,package
from build_conversation_providers import build,OUT
API=DATA+128;STATE=DATA+256;MESSAGE=DATA+512;OWNER=DATA+0x1000;EXPORTS=DATA+0x3000
class Machine(NativeMachine):
 def __init__(self,blob,names):
  super().__init__(blob,names)
  self.u.mem_map(0x4d000000,0x100000);self.u.mem_map(0x120000,4096)
  self.env={};self.heap=0x4d000000;self.allocated=[];self.freed=[];self.cache=[];self.titles=[]
  self.fail_alloc=False;self.fail_set=False;self.hidden_publication=False;self.set_attempts=0
  self.u.mem_write(API,struct.pack('<5I',3,0,0x120001,0x120005,1))
 def hook(self,u,address,size,data):
  # Avoid storing hundreds of thousands of image-hash loop instructions.
  if CODE<=address<CODE+65536:return
  r=[u.reg_read(reg) for reg in REGS];value=0
  if address==0x4418fdf0:value=0x777
  elif address==0x4418fe28:
   assert r[0]==0x777;value=123
  elif address in (0x44149d26,0x44149d3a):
   assert r[0]==123
   key=bytes(u.mem_read(r[1],64)).split(b'\0')[0]
   if address==0x44149d26:value=0 if self.hidden_publication and self.set_attempts else self.env.get(key,0)
   else:
    self.set_attempts+=1
    if not self.fail_set:self.env[key]=r[2];value=1
  elif address==0x453dc168:
   assert r[1:3]==[1,5] and r[0]<=16439
   if not self.fail_alloc:
    value=self.heap;self.heap+=0x10000;self.allocated.append((value,r[0]))
  elif address==0x453dce9c:self.freed.append(r[0])
  elif address in (0x441419ec,0x441419e0,0x44141a1c):self.cache.append((address,r[:2]))
  elif address==0x120000:
   raw=bytes(u.mem_read(r[1],100));end=next(i for i in range(0,100,2) if raw[i:i+2]==b'\0\0')
   self.titles.append(raw[:end].decode('utf-16le'))
  elif address==0x120004:pass
  else:raise AssertionError('Unexpected operation / worker execution '+hex(address))
  u.reg_write(UC_ARM_REG_R0,value);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def load(self,blob,names):
  _,_,size,_,count,_,_,_=struct.unpack_from('<8I',blob);image=bytearray(blob[32:32+size])
  for i in range(count):
   off=struct.unpack_from('<I',blob,32+size+i*4)[0]
   struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+CODE)
  self.u.mem_write(CODE,bytes(65536));self.u.mem_write(CODE,bytes(image));self.names=names
  # Replacing a module at the same address must also discard translated ARM
  # blocks. mem_write alone does not invalidate Unicorn's execution cache.
  self.u.ctl_remove_cache(CODE,CODE+65536)
  self.u.mem_write(STATE,bytes(20))
 def call(self,name,*args):
  u=self.u
  for reg,value in zip(REGS,(*args,0,0,0,0)[:4]):u.reg_write(reg,value)
  u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
  u.emu_start((CODE+self.names[name])|1,STOP,count=2000000)
  assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
  v=u.reg_read(UC_ARM_REG_R0);return v if v<0x80000000 else v-0x100000000
 def install(self,name):
  directory=OUT/name
  self.load((directory/'provisioner.ram').read_bytes(),symbols(directory/'provisioner.elf'))
  assert self.call('module_entry',API,STATE,1,0)==0
  return struct.unpack('<5I',self.u.mem_read(STATE,20))

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.blob,cls.names,cls.manifest=build()
  cls.owner_offsets=json.loads((OUT.parent/'conversation-owner-offline/offsets.json').read_text())
 def setUp(self):self.m=Machine(self.blob,self.names)
 def all(self):
  for name in self.manifest['providers']:
   state=self.m.install(name);self.assertEqual(state[1],1)
 def resolve(self):
  self.m.load(self.blob,self.names)
  self.m.u.mem_write(OWNER,bytes(self.owner_offsets['size']))
  return self.m.call('conversation_resolve',OWNER,EXPORTS)
 def test_all_verified_images_relocate_without_starting_workers(self):
  self.all();m=self.m;self.assertEqual(len(m.allocated),4)
  for name,item in self.manifest['providers'].items():
   ptr=m.env[item['key'].encode()];code=m.word(ptr+20)
   image=bytearray(m.u.mem_read(code,item['image_bytes']))
   for off in item['relocations']:
    struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]-code)
   self.assertEqual(bytes(image),(OUT/name/'image.bin').read_bytes())
  self.assertEqual(len(m.cache),16);self.assertFalse(m.freed)
 def test_resolver_exports_reference_only_persistent_code(self):
  self.all();self.m.u.mem_write(CODE,bytes(65536));self.assertEqual(self.resolve(),0)
  p=self.manifest['providers'];m=self.m
  code={n:m.word(m.env[i['key'].encode()]+20) for n,i in p.items()}
  expected=[code[n]+p[n]['exports'][e] for n,e in [('dsp','CREATE'),('dsp','REQUEST'),
    ('route','PROBE'),('route','CANCEL'),('hf','PROBE'),('hf','BIND'),('hf','AUDIO'),('hf','CANCEL'),('hf','PREPARE')]]
  self.assertEqual(list(struct.unpack('<9I',m.u.mem_read(OWNER+self.owner_offsets['api'],36))),expected)
  self.assertEqual(list(struct.unpack('<2I',m.u.mem_read(EXPORTS,8))),[code['owner']+p['owner']['exports'][n] for n in ('CREATE','REQUEST')])
 def test_repeated_provisioner_reuses_verified_allocation(self):
  first=self.m.install('dsp');second=self.m.install('dsp')
  self.assertEqual(second[1],2);self.assertEqual(first[2],second[2]);self.assertEqual(len(self.m.allocated),1)
 def test_changed_image_is_refused_without_overwriting_old_allocation(self):
  state=self.m.install('dsp');at=state[2]+64
  old=bytes(self.m.u.mem_read(at,1));self.m.u.mem_write(at,bytes([old[0]^1]))
  result=self.m.install('dsp');self.assertEqual(result[1],4)
  self.assertEqual(len(self.m.allocated),1);self.assertFalse(self.m.freed)
 def test_changed_header_or_relocation_is_not_accepted(self):
  for field in ('header','relocation'):
   self.setUp();state=self.m.install('dsp');item=self.manifest['providers']['dsp'];ptr=self.m.env[item['key'].encode()]
   if field=='header':self.m.u.mem_write(ptr+20,P(state[2]+4))
   else:self.m.u.mem_write(state[2]+item['relocations'][0],P(state[2]+item['image_bytes']))
   self.assertEqual(self.m.install('dsp')[1],4);self.assertEqual(len(self.m.allocated),1)
 def test_missing_provider_leaves_all_exports_zero(self):
  for name in ('hf','dsp','route'):self.m.install(name)
  self.assertEqual(self.resolve(),-1)
  self.assertEqual(bytes(self.m.u.mem_read(EXPORTS,8)),bytes(8))
  self.assertEqual(bytes(self.m.u.mem_read(OWNER+self.owner_offsets['api'],36)),bytes(36))
 def test_resolver_refuses_running_or_dirty_coordinator(self):
  self.all();self.assertEqual(self.resolve(),0)
  self.assertEqual(self.m.call('conversation_resolve',OWNER,EXPORTS),-1)
  self.assertEqual(bytes(self.m.u.mem_read(EXPORTS,8)),bytes(8))
 def test_allocation_failure_does_not_publish(self):
  self.m.fail_alloc=True;self.assertEqual(self.m.install('hf')[1],3)
  self.assertFalse(self.m.env);self.assertEqual(self.m.set_attempts,0)
 def test_ambiguous_publication_retains_code_and_cannot_repeat_in_same_module(self):
  self.m.hidden_publication=True;self.assertEqual(self.m.install('dsp')[1],5)
  self.assertFalse(self.m.freed);self.assertEqual(len(self.m.allocated),1)
  self.m.call('module_entry',API,STATE,1,0)
  self.assertEqual(len(self.m.allocated),1);self.assertEqual(self.m.set_attempts,1)
 def test_failed_publication_is_not_freed_after_attempt(self):
  self.m.fail_set=True;self.assertEqual(self.m.install('dsp')[1],5)
  self.assertFalse(self.m.freed);self.assertEqual(self.m.set_attempts,1)
 def test_foreign_environment_pointer_rejected_before_read(self):
  item=self.manifest['providers']['dsp'];self.m.env[item['key'].encode()]=0x1234
  self.assertEqual(self.m.install('dsp')[1],4);self.assertFalse(self.m.allocated)
 def test_USB_surface_is_status_only_and_stop_retains_code(self):
  self.m.install('dsp');self.m.u.mem_write(MESSAGE,P(1)+bytes(200))
  self.assertEqual(self.m.call('module_entry',API,STATE,4,MESSAGE),0)
  self.assertEqual(self.m.word(MESSAGE+68),20)
  self.m.u.mem_write(MESSAGE+4,b'\x01')
  self.assertEqual(self.m.call('module_entry',API,STATE,4,MESSAGE),-1)
  self.assertEqual(self.m.call('module_entry',API,STATE,3,0),0);self.assertFalse(self.m.freed)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
   hardware_executed=False,workers_started=False,full_provider_integration_tested=False,
   actual_ARM_provisioners_and_resolver_executed=True,
   exports_sha256=sha(Tests.blob),provisioners={n:i['provisioner_sha256'] for n,i in Tests.manifest['providers'].items()}),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
