"""Actual ARM coordinator/OSE queue; provider API completions are modeled.

No Bluetooth, DSP, microphone, network or handset access. Full provider
integration and immutable export validation remain separate requirements.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_conversation_owner import build,OUT
from build_ram_loader import sha
from test_bt_owner import WorkerMachine,MMI,WORKER
from test_bt_native import CODE,DATA,P
OWNER=DATA+0x1000;RESIDENT=0x600000;STUB=0x120000
API=('dsp_create','dsp_request','route_probe','route_cancel','hf_probe','hf_bind','hf_audio','hf_cancel','guard_prepare')
class Machine(WorkerMachine):
 def __init__(self,blob,names,offsets):
  super().__init__(blob,dict(names));self.offsets=offsets;self.calls=[];self.timeouts=0;self.fail=None
  self.u.mem_map(RESIDENT,0x10000);self.u.mem_map(STUB,4096);self.u.mem_map(0x4c048000,0x3000)
  _,_,size,_,count,_,_,_=struct.unpack_from('<8I',blob);image=bytearray(blob[32:32+size])
  for i in range(count):
   off=struct.unpack_from('<I',blob,32+size+i*4)[0]
   struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+RESIDENT)
  self.u.mem_write(RESIDENT,bytes(image));self.names={k:v+RESIDENT-CODE for k,v in names.items()}
  self.names['bt_owner_entry']=self.names['conversation_entry']
  self.u.mem_write(OWNER+offsets['api'],struct.pack('<9I',*[STUB+i*4+1 for i in range(9)]))
  self.u.mem_write(0x4c0ba0bc,P(0xbbb));self.u.mem_write(0x4c04a748,P(0x448fc949))
 def field(self,name,value=None):
  at=OWNER+self.offsets[name]
  if value is not None:self.u.mem_write(at,P(value))
  return self.word(at)
 def hook(self,u,address,size,data):
  if address==0x44ca5df8:
   assert self.in_worker and u.reg_read(UC_ARM_REG_R0)==100
   if self.queue:result=self.queue.pop(0)
   elif self.timeouts:self.timeouts-=1;result=0
   else:self.blocked=True;u.emu_stop();return
  elif STUB<=address<STUB+36:
   assert self.in_worker,'Provider operation escaped coordinator process'
   name=API[(address-STUB)//4];arg=u.reg_read(UC_ARM_REG_R1)
   self.calls.append((name,arg));result=-1 if self.fail==name else 0
   if not result:self.provider(name,arg)
  else:return super().hook(u,address,size,data)
  u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def provider(self,name,arg):
  if name=='dsp_create':
   for n,v in {'dsp.phase':1,'dsp.controller_pid':WORKER,'dsp.audio.pid':0x900,'dsp.audio.bluetooth_pid':0xbbb}.items():self.field(n,v)
  elif name=='route_probe':
   if not arg:
    for n,v in {'route.pid':0x901,'route.controller_pid':WORKER,'route.auc_pid':0xbbb}.items():self.field(n,v)
   else:
    for n,v in {'route.phase':1,'route.busy':1,'route.held':1,'route.touched':1}.items():self.field(n,v)
  elif name=='hf_probe':
   if not arg:self.field('hf.pid',0x902);self.field('hf.controller_pid',WORKER)
   else:self.field('hf.busy',1);self.field('hf.record.phase',1)
  elif name=='hf_bind':
   for n,v in {'hf.bridge.path':OWNER+self.offsets['hf.audio.phase'],
      'hf.bridge.dsp':OWNER+self.offsets['dsp'],'hf.bridge.route':OWNER+self.offsets['route'],
      'hf.bridge_bound':1}.items():self.field(n,v)
  elif name=='hf_audio':self.field('hf.audio.phase',1)
  elif name=='dsp_request':
   if arg==1:self.field('dsp.phase',2);self.field('dsp.audio.busy',1)
   elif arg==2:
    self.field('dsp.phase',5 if self.field('dsp.phase')==1 else 4)
  elif name=='route_cancel':self.field('route.cancel',1)
  elif name=='hf_cancel':self.field('hf.cancel',1)
 def tick(self,n=1):self.timeouts=n;self.pump()
 def heartbeat(self):
  assert self.call('conversation_request',OWNER,2)==0;self.pump()

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.blob,cls.names,cls.offsets=build()
 def setUp(self):self.m=Machine(self.blob,self.names,self.offsets)
 def start(self):
  m=self.m;self.assertEqual(m.call('conversation_create',OWNER),0);m.pump();m.tick()
  self.assertEqual(m.field('phase'),2)
 def connect(self):
  self.start();m=self.m;m.field('hf.record.phase',3);m.field('hf.hf.phase',5);m.field('hf.sco.phase',2)
  m.tick(3);self.assertEqual(m.field('phase'),3)
  m.field('hf.audio.phase',2);m.u.mem_write(0x4c0495c2,b'\x01');m.tick(3)
  self.assertEqual(m.field('phase'),4)
 def talk(self):
  self.connect();m=self.m
  m.field('route.phase',2);m.field('route.touched',5)
  m.u.mem_write(OWNER+self.offsets['route.expected'],struct.pack('<5I',2,2,1,2,0))
  m.tick();self.assertEqual(m.field('phase'),5)
  m.field('dsp.phase',3);m.field('dsp.audio.monitor_dirty',1);m.tick()
  self.assertEqual(m.field('phase'),6)
 def restore_dsp(self):
  m=self.m
  for n,v in {'dsp.phase':5,'dsp.lease.phase':4,'dsp.lease.owner':OWNER+self.offsets['dsp'],
    'dsp.audio.busy':0,'dsp.audio.active':0,'dsp.audio.monitor_dirty':0,
    'dsp.audio.monitor_writes':149,'dsp.audio.port.sends':12,'dsp.audio.pause_used':1,
    'dsp.audio.sampled':1,'dsp.audio.auc_calls':1,'dsp.audio.callback_pid':0xbbb}.items():m.field(n,v)
  m.u.mem_write(OWNER+self.offsets['dsp.audio.sample'],struct.pack('<8I',0,12,0x68b5b0d8,3,0x10001,0x10001,1203,(12<<16)|149))
 def release_pcm(self):
  m=self.m;m.field('route.phase',4);m.field('route.touched',4)
  m.u.mem_write(OWNER+self.offsets['route.backup']+16,P(1));m.u.mem_write(OWNER+self.offsets['route.expected']+16,P(1))
  m.u.mem_write(0x4c0489e9+196,b'\x04')
 def hf_closed(self):
  for n in ('hf.busy','hf.audio.phase','hf.record.phase','hf.sco.phase','hf.incoming.phase',
            'hf.dte.claimed','hf.dte.slot[6]','hf.peer.connection','hf.guard.active'):self.m.field(n,0)
 def test_all_provider_creation_and_requests_belong_to_coordinator(self):
  self.start();m=self.m
  for n in ('dsp.controller_pid','hf.controller_pid','route.controller_pid'):self.assertEqual(m.field(n),WORKER)
  self.assertEqual(m.field('ui_pid'),MMI);self.assertEqual(m.field('pid'),WORKER)
  self.assertEqual([n for n,_ in m.calls],['guard_prepare','dsp_create','route_probe','hf_probe','hf_bind','hf_probe'])
 def test_talk_has_no_fifteen_second_limit_with_screen_heartbeat(self):
  self.talk();m=self.m
  for _ in range(40):m.heartbeat();m.tick(10)
  self.assertEqual(m.field('phase'),6)
  self.assertEqual(m.calls.count(('dsp_request',3)),40)
  self.assertNotIn(('dsp_request',2),m.calls)
 def shared_path(self):
  m=self.m;handle=bytes.fromhex('200000ff00ff')
  m.field('hf.audio.tag',0x70000001)
  m.u.mem_write(OWNER+self.offsets['hf.audio.handle'],handle)
  own=bytearray(20);own[0]=1;own[1:7]=handle
  struct.pack_into('<II',own,12,0x70000001,m.field('hf.pid'))
  other=bytearray(20);other[0]=1;other[1:7]=bytes.fromhex('210001ff00ff')
  struct.pack_into('<II',other,12,1234,65762)
  m.u.mem_write(0x4c0494f8,bytes(own+other)+bytes(160))
  slots=bytearray(32);slots[2:11]=bytes([1,0,0,255,255,255,2,1,1]);slots[16]=1
  m.u.mem_write(0x4c04966c,bytes(slots));m.u.mem_write(0x4c0495c2,b'\2')
  m.u.mem_write(0x4c0489e9+184,b'\x90');m.u.mem_write(0x4c0489e9+196,b'\x10')
  m.u.mem_write(0x4c048797,b'\4\2')
 def test_known_transient_playback_does_not_stop_call_and_keeps_lease_alive(self):
  self.talk();self.shared_path();m=self.m
  for _ in range(3):m.heartbeat();m.tick(10)
  self.assertEqual(m.field('phase'),6);self.assertEqual(m.calls.count(('dsp_request',3)),3)
  words=struct.unpack('<8I',m.u.mem_read(OWNER+self.offsets['shared_audio'],32))
  self.assertEqual(words[:4],(1,30,30,30))
  m.u.mem_write(0x4c0495c2,b'\1');m.tick()
  self.assertEqual(m.field('phase'),6)
  self.assertEqual(m.word(OWNER+self.offsets['shared_audio']+16),1)
  self.assertNotIn(('dsp_request',2),m.calls)
 def test_shared_path_still_stops_for_route_changes_unknown_client_or_five_second_bound(self):
  for address,value in ((0x4c0489e9+184,b'\x20'),(0x4c0494f8+36,P(65763)),(0x4c04966c+4,b'\1')):
   with self.subTest(address=address):
    self.setUp();self.talk();self.shared_path();m=self.m;m.u.mem_write(address,value);m.tick()
    self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('stop_snapshot'),6)
  self.setUp();self.talk();self.shared_path();m=self.m
  for _ in range(5):m.heartbeat();m.tick(10)
  self.assertEqual(m.field('phase'),6);m.tick();self.assertEqual(m.field('phase'),7)
  self.assertEqual(m.word(OWNER+self.offsets['shared_audio']+20),5)
 def test_Back_during_shared_audio_still_requests_ordered_stop(self):
  self.talk();self.shared_path();m=self.m;m.tick()
  self.assertEqual(m.call('conversation_request',OWNER,1),0);m.pump();m.tick()
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.calls[-1],('dsp_request',2))
 def test_stop_orders_DSP_PCM_HFP_and_final_route_cleanup(self):
  self.talk();m=self.m;m.call('conversation_request',OWNER,1);m.pump();m.tick()
  self.assertEqual(m.field('phase'),7);self.assertFalse(any(n=='route_cancel' for n,_ in m.calls))
  self.restore_dsp();m.tick();self.assertEqual(m.field('phase'),8)
  self.assertFalse(any(n=='hf_cancel' for n,_ in m.calls))
  self.release_pcm();m.tick();self.assertEqual(m.field('phase'),9)
  self.hf_closed();m.tick();self.assertEqual(m.field('phase'),10)
  for n in ('route.phase','route.busy','route.held','route.touched'):m.field(n,0)
  m.tick();self.assertEqual(m.field('phase'),11)
  self.assertEqual(sum(n=='hf_cancel' for n,_ in m.calls),1)
 def test_remote_Bluetooth_close_intent_starts_cleanup(self):
  self.talk();self.m.field('hf.bridge_close_requested',1);self.m.tick()
  self.assertEqual(self.m.field('phase'),7);self.assertEqual(self.m.calls[-1],('dsp_request',2))
 def test_GUI_disappearance_stops_without_any_USB_or_GUI_code(self):
  self.talk();m=self.m;m.heartbeat();m.u.mem_write(CODE,bytes(65536));m.tick(30)
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.calls[-1],('dsp_request',2))
  words=struct.unpack('<8I',m.u.mem_read(OWNER+self.offsets['stop_snapshot'],32))
  self.assertEqual(words[:3],(2,6,30))
 def test_transient_stop_trigger_remains_after_native_flags_recover(self):
  self.talk();m=self.m;m.u.mem_write(0x4c0495c2,b'\2');m.tick()
  self.assertEqual(m.field('phase'),7)
  snapshot=bytes(m.u.mem_read(OWNER+self.offsets['stop_snapshot'],32))
  words=struct.unpack('<8I',snapshot)
  self.assertEqual(words[:2],(6,6));self.assertEqual(words[5],2)
  m.u.mem_write(0x4c0495c2,b'\1');m.tick(35)
  self.assertEqual(bytes(m.u.mem_read(OWNER+self.offsets['stop_snapshot'],32)),snapshot)
 def test_distinguishes_remote_HF_loss_from_DSP_stop(self):
  for field,value,reason in [('hf.hf.phase',0,4),('dsp.phase',6,5),('hf.bridge_close_requested',1,3)]:
   with self.subTest(field=field):
    self.setUp();self.talk();self.m.field(field,value);self.m.tick()
    self.assertEqual(self.m.field('stop_snapshot'),reason)
 def test_stop_before_initialization_does_not_publish_service(self):
  m=self.m;m.call('conversation_create',OWNER);m.call('conversation_request',OWNER,1);m.pump();m.tick()
  self.assertNotIn(('hf_probe',1),m.calls);self.assertEqual(m.field('phase'),7)
 def test_foreign_heartbeat_does_not_keep_conversation_alive(self):
  self.talk();m=self.m;m.heartbeat()
  for _ in range(30):
   ptr=m.allocate(8,0x43564f11,MMI+1);m.u.mem_write(ptr+4,P(2));m.queue.append(ptr);m.pump();m.tick()
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('ignored'),30)
 def test_route_refusal_causes_no_DSP_start_and_can_release(self):
  self.connect();m=self.m
  for n,v in {'route.error':1,'route.phase':0,'route.busy':0,'route.held':0,'route.touched':0}.items():m.field(n,v)
  m.tick();self.assertEqual(m.field('phase'),7);self.assertNotIn(('dsp_request',1),m.calls)
  m.tick();self.assertEqual(m.field('phase'),8);m.tick();self.assertEqual(m.field('phase'),9)
 def test_uncertain_DSP_never_closes_route_or_HFP(self):
  self.talk();m=self.m;m.field('hf.bridge_close_requested',1);m.tick()
  m.field('dsp.phase',6);m.field('dsp.audio.port.uncertain',1);m.tick()
  self.assertEqual(m.field('phase'),12)
  self.assertFalse(any(n in ('hf_cancel','route_cancel') for n,_ in m.calls))
 def test_failed_keepalive_requests_ordered_stop(self):
  self.talk();m=self.m;m.fail='dsp_request';m.tick(10)
  self.assertEqual(m.field('phase'),12);self.assertEqual(m.field('error'),10)
  self.assertFalse(any(n=='hf_cancel' for n,_ in m.calls))
 def test_foreign_audio_path_prevents_open_and_route_start(self):
  self.start();m=self.m;m.field('hf.hf.phase',5);m.field('hf.sco.phase',2)
  m.u.mem_write(0x4c0495c2,b'\x01');m.tick(10)
  self.assertEqual(m.field('phase'),2);self.assertFalse(any(n=='hf_audio' for n,_ in m.calls))
 def test_stop_timeout_pins_without_resending_mutation(self):
  self.talk();m=self.m;m.call('conversation_request',OWNER,1);m.pump();m.tick(302)
  self.assertEqual(m.field('phase'),12);self.assertEqual(m.calls.count(('dsp_request',2)),1)
 def test_duplicate_stop_has_one_request(self):
  self.talk();m=self.m
  for _ in range(5):m.call('conversation_request',OWNER,1)
  m.pump();m.tick(5);self.assertEqual(m.calls.count(('dsp_request',2)),1)
 def test_create_failure_leaves_no_pending_owner(self):
  m=self.m;m.create_fail=True;self.assertEqual(m.call('conversation_create',OWNER),-1)
  self.assertEqual(m.field('pid'),0);self.assertFalse(m.allocations)
 def test_missing_provider_export_refused_before_process_creation(self):
  m=self.m;m.u.mem_write(OWNER+self.offsets['api']+32,P(0))
  self.assertEqual(m.call('conversation_create',OWNER),-1)
  self.assertEqual(m.create_count,0);self.assertFalse(m.allocations)
 def test_late_verified_DSP_cleanup_resumes_without_repeat_stop(self):
  self.talk();m=self.m;m.call('conversation_request',OWNER,1);m.pump();m.tick(302)
  self.assertEqual(m.field('phase'),12)
  self.restore_dsp();m.tick();self.assertEqual(m.field('phase'),8)
  self.assertEqual(m.calls.count(('dsp_request',2)),1)
  self.assertEqual(sum(n=='route_cancel' for n,_ in m.calls),1)
 def test_late_incomplete_DSP_evidence_cannot_unpin_timeout(self):
  self.talk();m=self.m;m.call('conversation_request',OWNER,1);m.pump();m.tick(302)
  self.restore_dsp();m.field('dsp.audio.port.uncertain',1);m.tick(10)
  self.assertEqual(m.field('phase'),12)
  self.assertFalse(any(n=='route_cancel' for n,_ in m.calls))

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
  hardware_executed=False,provider_implementations_integrated=False,
  actual_ARM_coordinator_and_OSE_loop_executed=True,provider_API_responses_modeled=True,
  worker_sha256=sha(Tests.blob)),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
