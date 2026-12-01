"""Execute all four independently relocated ARM providers in separate OSE contexts.

This integration gate covers creation, ping, binding, service publication and
cancellation. Native audio is forbidden. Bluetooth replies are synthetic;
the original request wrappers execute. No hardware or active SCO is tested.
"""
import json, struct, unittest
from unicorn.arm_const import UC_ARM_REG_CPSR
from test_conversation_providers import Machine as ProvisionMachine, OWNER, EXPORTS
from test_bt_native import CODE, STOP, STACK, P, REGS
from test_conversation_providers import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR
from build_conversation_providers import build, OUT
from test_bt_native import PID

MMI=0x777

class Machine(ProvisionMachine):
 def __init__(self,blob,names,manifest):
  super().__init__(blob,names)
  self.owner=OWNER
  self.current=MMI;self.processes={};self.messages={};self.signal_next=0x500000
  self.events=[];self.blocked=False
  self.u.mem_map(0x300000,0x40000);self.u.mem_map(0x500000,0x20000)
  self.u.mem_map(0x4c030000,0x30000)
  self.u.mem_write(0x4c0ba0bc,P(0xbbb));self.u.mem_write(0x4c03a0f8,P(0xccc))
  self.u.mem_write(0x4c04a748,P(0x448fc949));self.u.mem_write(0x4c04a74c,P(0x448fca95))
  self.offsets=json.loads((OUT.parent/'conversation-owner-offline/offsets.json').read_text())
  for name in manifest['providers']:assert self.install(name)[1]==1
  self.load(blob,names);self.u.mem_write(OWNER,bytes(self.offsets['size']))
  assert self.call('conversation_resolve',OWNER,EXPORTS)==0
  self.create,self.request=struct.unpack('<2I',self.u.mem_read(EXPORTS,8))
 def field(self,name):return self.word(self.owner+self.offsets[name])
 def invoke(self,address,*args):
  self.names['_invoke']=address-CODE
  return self.call('_invoke',*args)
 def hook(self,u,address,size,data):
  if CODE<=address<CODE+65536:return
  if 0x4d000000<=address<0x4d100000:return
  r=[u.reg_read(x) for x in REGS];result=0
  if address==0x4418fdf0:result=self.current
  elif address==0x4418fcdc:
   assert 4<=r[0]<=8192,('signal allocation',r[0],hex(r[1]))
   result=self.signal_next;self.signal_next+=(r[0]+31)&~31
   self.messages[result]=(self.current,r[0]);u.mem_write(result,P(r[1])+bytes(r[0]-4))
  elif address==0x4418fdd4:
   assert r[0]==0 and r[3]==16384 and not r[2]&3
   assert 0x4d000000<=r[2]<0x4d100000
   sp=u.reg_read(UC_ARM_REG_SP)
   assert [self.word(sp+i*4) for i in range(6)]==[30,0,0,0,0,0]
   name=bytes(u.mem_read(r[1],32)).split(b'\0')[0].decode()
   result=0x900+len(self.processes)
   self.processes[result]=dict(name=name,entry=r[2],queue=[],context=None,
     started=False,stack=0x304000+len(self.processes)*0x4000,ticks=0)
   self.events.append(('create',self.current,result,name))
  elif address==0x4418fff4:self.processes[r[0]]['started']=True
  elif address==0x4418fce8:
   ptr=self.word(r[0]);assert ptr in self.messages
   assert r[1] in self.processes,'Unexpected native audio/radio request'
   self.processes[r[1]]['queue'].append(ptr);u.mem_write(r[0],P(0))
   self.events.append(('send',self.current,r[1],self.word(ptr)))
  elif address==0x4418fd38:result=self.messages[self.word(r[0])][0]
  elif address==0x4418fd08:
   ptr=self.word(r[0]);self.messages.pop(ptr);u.mem_write(r[0],P(0))
  elif address in (0x4418fcf8,0x44ca5df8):
   process=self.processes[self.current];selection=r[0] if address==0x4418fcf8 else r[1]
   assert self.word(selection) in (0,1)
   if process['queue']:
    result=process['queue'].pop(0)
    if self.word(selection):assert self.word(result)==self.word(selection+4)
   elif address==0x44ca5df8 and process['ticks']:
    assert r[0] in (100,250);process['ticks']-=1
   else:self.blocked=True;u.emu_stop();return
  else:return super().hook(u,address,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def pump(self,pid,ticks=0):
  p=self.processes[pid];assert p['started'];u=self.u
  parent=u.context_save();previous=self.current;self.current=pid;self.blocked=False;p['ticks']=ticks
  try:
   if p['context']:
    u.context_restore(p['context']);entry=u.reg_read(UC_ARM_REG_PC)|(1 if u.reg_read(UC_ARM_REG_CPSR)&32 else 0)
   else:
    u.reg_write(UC_ARM_REG_SP,p['stack']);u.reg_write(UC_ARM_REG_LR,STOP);entry=p['entry']
   u.emu_start(entry,STOP,count=300000)
   assert self.blocked,'Process returned or failed to yield: '+p['name']
   p['context']=u.context_save()
  finally:self.current=previous;u.context_restore(parent)
 def start(self):
  assert self.invoke(self.create,self.owner)==0
  self.pump(self.field('pid'))
 def stop(self):assert self.invoke(self.request,self.owner,1)==0
 def cleanup(self,reverse=False):
  for _ in range(12):
   for pid in sorted(self.processes,reverse=reverse):self.pump(pid,1)

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.blob,cls.names,cls.manifest=build()
 def setUp(self):self.m=Machine(self.blob,self.names,self.manifest)
 def check_done(self):
  m=self.m;self.assertEqual(m.field('phase'),11)
  self.assertEqual(m.field('error'),0);self.assertEqual(m.field('dsp.phase'),5)
  self.assertEqual(m.field('hf.bridge_bound'),1)
  self.assertEqual(m.field('hf.bridge.dsp'),OWNER+m.offsets['dsp'])
  self.assertEqual(m.field('hf.bridge.route'),OWNER+m.offsets['route'])
  self.assertEqual(m.field('hf.bridge.path'),OWNER+m.offsets['hf.audio.phase'])
  for field in ('hf.busy','route.busy','hf.audio.phase','route.held','route.touched','dsp.audio.monitor_writes','dsp.audio.port.sends'):
   self.assertEqual(m.field(field),0,field)
  self.assertFalse(m.messages)
 def test_all_real_providers_start_in_independent_processes(self):
  m=self.m;m.start();controller=m.field('pid')
  self.assertEqual(len(m.processes),4)
  self.assertEqual([e[1] for e in m.events if e[0]=='create'],[MMI,controller,controller,controller])
  m.stop();m.cleanup();self.check_done()
 def test_stop_before_coordinator_receives_initial_message(self):
  m=self.m;self.assertEqual(m.invoke(m.create,OWNER),0);m.stop()
  m.pump(m.field('pid'));m.cleanup(reverse=True);self.check_done()
 def test_provider_readiness_can_arrive_in_reverse_order(self):
  m=self.m;m.start();m.stop()
  for pid in sorted(m.processes,reverse=True):m.pump(pid)
  m.cleanup(reverse=True);self.check_done()
 def test_erased_GUI_code_does_not_break_cleanup(self):
  m=self.m;m.start();m.stop();m.u.mem_write(CODE,bytes(65536));m.u.ctl_remove_cache(CODE,CODE+65536)
  m.cleanup();self.check_done()
 def test_missing_GUI_heartbeat_cancels_before_late_provider_readiness(self):
  m=self.m;m.start();m.pump(m.field('pid'),30)
  self.assertEqual(m.field('stop_requested'),1)
  m.cleanup();self.check_done()

class ServiceMachine(Machine):
 """Same real providers; execute stock Bluetooth marshalling wrappers too."""
 def __init__(self,*args):
  self.native_sent=[]
  super().__init__(*args)
  self.u.mem_map(0x4c020000,0x10000);self.u.mem_map(0x4c0ab000,0x1000)
  self.u.mem_write(0x4c023078,P(0x443d9ce0));self.u.mem_write(0x4c0ba014,P(0xaaa))
 def hook(self,u,address,size,data):
  if CODE<=address<CODE+65536 or 0x4d000000<=address<0x4d100000:return
  # Real original-firmware wrappers, not simulated provider API completions.
  if any(a<=address<b for a,b in ((0x44c101e0,0x44c1025e),(0x449a1000,0x449a2970),
    (0x44c07cd0,0x44c07e40),(0x44c02440,0x44c0265c),(0x44c077e0,0x44c078c4),
    (0x44c4751c,0x44c4752c))):return
  r=[u.reg_read(x) for x in REGS];result=0
  if address==0x44c9db54:
   return super().hook(u,0x4418fcdc,size,data)
  elif address==0x44c9db5c:
   ptr=self.word(r[0]);source,length=self.messages.pop(ptr)
   assert source==self.current and r[1] in (PID,0xccc,0xaaa)
   self.native_sent.append((self.current,r[1],bytes(u.mem_read(ptr,length))))
   u.mem_write(r[0],P(0))
  elif address in (0x44ca6270,0x44ca5314):
   return super().hook(u,0x4418fd38 if address==0x44ca6270 else 0x4418fd08,size,data)
  elif address==0x44ca5df8 and not r[0]:pass
  elif address==0x44bfe668:pass
  elif address==0x44ca3be8:result=self.current
  else:return super().hook(u,address,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def native(self,raw,source=PID):
  ptr=self.signal_next;self.signal_next+=(len(raw)+31)&~31
  self.messages[ptr]=(source,len(raw));self.u.mem_write(ptr,raw)
  pid=self.field('hf.pid');self.processes[pid]['queue'].append(ptr);self.pump(pid)
 def listen(self):
  self.start()
  for pid in list(self.processes)[1:]:self.pump(pid)
  self.pump(self.field('pid'),1);self.pump(self.field('hf.pid'))
  assert self.field('phase')==2
 def register(self):
  self.listen()
  generation=self.word(self.owner+self.offsets['hf']+12);base=0x43400000|(generation<<4)
  self.native(P(0x3dd1)+P(0x434b0000|generation)+bytes(4),0xaaa)
  self.native(struct.pack('<IIIIBBBB',0x3ec8,base+12,0,0x12345678,33,0,9,0))
  for i in range(3):self.native(struct.pack('<III',0x3ec4,base+8+i,0))
  for i in range(8):self.native(struct.pack('<III',0x3ec3 if i in (4,5) else 0x3ec5,base+i,0))
  assert self.field('hf.record.phase')==3

class ServiceTests(unittest.TestCase):
 setUpClass=classmethod(Tests.setUpClass.__func__)
 check_done=Tests.check_done
 def setUp(self):self.m=ServiceMachine(self.blob,self.names,self.manifest)
 def test_registered_service_cleans_up_through_real_providers(self):
  m=self.m;m.register();m.stop();m.cleanup()
  self.assertEqual(m.field('phase'),9)
  m.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
  m.native(P(0x3ec9)+P(0x4340002c)+bytes(4))
  m.cleanup();self.check_done()
  ids=[struct.unpack_from('<I',v)[0] for _,_,v in m.native_sent]
  self.assertEqual(ids.count(0x3e1a),1);self.assertEqual(ids.count(0x3e1b),1)
  self.assertFalse(any(i in ids for i in (0x3c58,0x3c59,0x3df1,0x3df4)))
 def test_cancel_pending_subscription_does_not_publish_service(self):
  m=self.m;m.listen();m.stop();m.cleanup()
  m.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
  m.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
  m.cleanup();self.check_done()
  self.assertFalse(any(v[:4]==P(0x3e1a) for _,_,v in m.native_sent))

if __name__=='__main__':
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (Tests,ServiceTests)])
 r=unittest.TextTestRunner(verbosity=2).run(suite)
 (OUT/'process-verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
   provider_packages={n:p['package_sha256'] for n,p in Tests.manifest['providers'].items()},
   all_four_actual_ARM_providers=True,process_scheduler_modeled=True,provider_API_stubs=False,
   scope='create, ping, bind, service publication and cancellation',active_SCO_tested=False,hardware_executed=False),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
