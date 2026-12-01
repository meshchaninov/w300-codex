"""All resident ARM providers plus stock wrappers in a modeled Bluetooth call.

OSE scheduling, remote events, codec effects and DSP peripherals are synthetic.
The ARM provider APIs are never stubbed. No handset or network access.
"""
import json,struct,unittest
from unicorn import UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_conversation_processes import ServiceMachine,MMI
from test_conversation_providers import OWNER
from test_bt_native import CODE,DATA,P,PID,REGS
from build_conversation_providers import build,OUT
from build_ram_loader import ROOT
from test_dsp_same_value import RECIPE
from build_dsp_pcm_monitor import logical
from build_dsp_pcm_crossbridge import model

AUC=0xbbb;SLOT=0x4c04a748;ORIGINAL=0x448fc949
CONTROL,ADDRESS,DSP_DATA,GATE=0xfa040024,0xfa040028,0xfa04002c,0xf9090014
PACKET,SIGNAL,REPLY=DATA+0xc000,DATA+0xc100,DATA+0xc200

class Machine(ServiceMachine):
 def __init__(self,*args):
  self.auc_requests=[];self.auc_index=0;self.original_events=[];self.forwarded=[]
  self.port_packets=[];self.port_frees=[];self.program_writes=[];self.io_writes=[];self.gate_writes=[]
  self.credited=0;self.pending=False;self.current_word=0;self.write_value=0
  self.skip_restore=False;self.ack_timeout=False;self.write_base=0
  super().__init__(*args)
  self.hf_offsets=json.loads((ROOT/'build/bt-hf-interlock-offline/offsets.json').read_text())
  self.dsp_offsets=json.loads((ROOT/'build/dsp-bridge-session-offline/offsets.json').read_text())
  self.u.mem_map(0xfa040000,4096);self.u.mem_map(0xf9090000,4096)
  self.u.mem_write(0x4c023834,b'\2');self.u.mem_write(0x4c0496c4,P(AUC))
  self.u.mem_write(0x4c04bbb8,('/ifs/settings/acoustic/farfield_rec.apf\0').encode('utf-16le'))
  self.u.mem_write(0x4c0489e9+184,b'\x20');self.u.mem_write(0x4c0489e9+196,b'\x04')
  self.u.mem_write(0x4c0495ca,bytes.fromhex('0100785634120000887766554433'))
  self.pairs={0xb10c:0x100,0x2e2a:0x12345678,0x2e46:0x000103e7}
  self.pairs.update({0x2e2c+2*i:v for i,v in enumerate(RECIPE)})
  raw=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes()
  for i in range(192):
   a,b=struct.unpack_from('<HH',raw,0x100+4*i);self.pairs[0x80+2*i]=(a<<16)|b
  self.pairs.update({0x2b70+2*i:0x12340000+i for i in range(16)});self.pairs[0x2b7a]=0
  self.original_code={k:v for k,v in self.pairs.items() if 0x80<=k<0x200}
  changes=json.loads((ROOT/'research/w300-dsp-pcm-mic-tail-candidate.json').read_text())
  self.edits={r['word']:r for r in changes['changed_pairs']}
  self.dsp_code=logical((ROOT/'build/dsp-pcm-mic-tail-candidate/image.bin').read_bytes())
  self.ports={0x4003:9,0x4007:0,0x4008:0,0x401a:list(range(1,9)),0x401b:list(range(100,108)),0x4016:[],0x4017:[]}
  self.u.hook_add(UC_HOOK_MEM_READ,self.mmio_read,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.mmio_write,begin=0xfa040000,end=0xfa040fff)
  self.u.hook_add(UC_HOOK_MEM_WRITE,self.gate_write,begin=0xf9090000,end=0xf9090fff)
 def haddr(self,name):return self.owner+self.offsets['hf']+self.hf_offsets[name]
 def dfield(self,name):return self.word(self.owner+self.offsets['dsp']+self.dsp_offsets[name])
 def service_base(self):return 0x43400000|(self.word(self.haddr('pid')+12)<<4)
 def incoming_tag(self):return 0x434b0000|self.word(self.haddr('pid')+12)
 def sco_tag(self):return self.word(self.haddr('sco')+4)
 def audio_tag(self):return self.word(self.haddr('audio')+4)
 def start(self):
  if not self.field('pid'):return super().start()
  assert self.field('phase')==11
  assert self.invoke(self.request,self.owner,3)==0
  self.pump(self.field('pid'),1);self.pump(self.field('hf.pid'))
  self.pump(self.field('pid'),1);self.pump(self.field('dsp.audio.pid'));self.pump(self.field('route.pid'))
  self.pump(self.field('pid'),1);assert self.field('phase')==2
 def return_value(self,u,result=0):
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def hook(self,u,address,size,data):
  if CODE<=address<CODE+65536 or 0x4d000000<=address<0x4d100000:return
  if self.owner<=address<self.owner+self.offsets['size']:return # Native per-owner trampolines.
  r=[u.reg_read(x) for x in REGS];result=0
  if any(a<=address<b for a,b in ((0x44c06398,0x44c065d8),(0x448faa34,0x448faaec),
    (0x448fad94,0x448fae10),(0x4490ca70,0x4490caac),(0x4490c95c,0x4490c960),
    (0x448fc948,0x448fca88))):
   if address==0x448fc948:self.original_events.append(bytes(u.mem_read(r[0],2)))
   return
  if address==0x44967384:u.mem_write(r[1],b'abcdef')
  elif address==0x45136190:self.forwarded.append(r[:2]);result=123
  elif address in (0x44c9db5c,0x44c991a0) and (address==0x44c991a0 or r[1]==AUC):
   ptr=self.word(r[0]);source,length=self.messages.pop(ptr)
   assert source==self.current
   if self.word(ptr)==0x3c59:
    # Independent boundary check: do not release hardware below running code.
    assert self.field('dsp.phase')==5 and not self.field('dsp.audio.monitor_dirty')
    assert self.code_matches() and (self.ports[0x4007],self.ports[0x4008])==(0,0)
    assert self.field('route.touched')<=4 and self.u.mem_read(0x4c0489e9+196,1)[0]&4
   target=r[1]
   if address==0x44c991a0:
    assert r[1:3]==[self.field('hf.pid'),PID];target=PID
   self.native_sent.append((self.current,target,bytes(u.mem_read(ptr,length))));u.mem_write(r[0],P(0))
  elif address==0x4418fce8 and r[1]==AUC:
   ptr=self.word(r[0]);source,length=self.messages.pop(ptr);assert length==16
   self.auc_requests.append((source,bytes(u.mem_read(ptr,length))));u.mem_write(r[0],P(0))
  elif self.current==AUC and address==0x449a07c0:
   assert r[0]==6;result=PACKET
  elif self.current==AUC and address==0x449a0e60:
   assert r[:3]==[12,PACKET,0]
   packet=bytes(u.mem_read(PACKET,6));op,slot,enabled=struct.unpack('<3H',packet)
   assert op in (0x902,0x904) and slot==0 and enabled in (0,1)
   if enabled:assert self.code_matches(bool(self.field('dsp.audio.monitor_dirty')))
   self.port_packets.append(packet);mask=0x10000 if op==0x902 else 1
   self.pairs[0x2e44]=(self.pairs[0x2e44]&~mask)|(mask if enabled else 0)
  elif self.current==AUC and address==0x44ca5df8:
   select=struct.unpack('<2I',u.mem_read(r[1],8))
   if select==(1,0x43445814):
    assert r[0]==40
    if self.pairs[0x2e44]==0x10001 and self.field('dsp.audio.monitor_dirty'):self.run_dsp()
   else:
    assert r[0]==500 and select in ((1,444),(1,445))
    if not self.ack_timeout:
     op,slot,en=struct.unpack('<3H',self.port_packets[-1])
     u.mem_write(REPLY,struct.pack('<3H',op+1,slot,en));u.mem_write(SIGNAL,P(select[1])+P(REPLY));result=SIGNAL
  elif self.current==AUC and address==0x44ca5314:
   assert self.word(r[0])==SIGNAL;self.port_frees.append(SIGNAL);u.mem_write(r[0],P(0))
  elif self.current==AUC and address==0x449a081c:
   assert r[0] in (PACKET,REPLY);self.port_frees.append(r[0])
  else:return super().hook(u,address,size,data)
  self.return_value(u,result)
 def code_matches(self,patched=False):
  return all(self.pairs[a]==(self.edits[a]['after'] if patched and a in self.edits else v)
    for a,v in self.original_code.items() if not (patched and a in (0xde,0xe0)))
 def run_dsp(self):
  assert self.code_matches(True)
  state=self.pairs[0xe0]&65535
  if state==2 and self.skip_restore:return
  mem={}
  for word in (0xde,0xe0,0xe2,0xe4):mem[word]=self.pairs[word]>>16;mem[word+1]=self.pairs[word]&65535
  self.io_writes+=model(self.dsp_code,self.ports,mem)['writes']
  if mem[0xe1] in (1,3):
   mem.update({0x2b82:8,0x2b7e:8});self.ports[0x401a]=list(range(1,9));self.ports[0x401b]=list(range(100,108))
   self.io_writes+=model(self.dsp_code,self.ports,mem,start=0x162,buffers=dict.fromkeys(range(0x5000,0x5008),0))['writes']
   self.io_writes+=model(self.dsp_code,self.ports,mem,start=0x2bd)['writes']
  for word in (0xde,0xe0,0xe2,0xe4):self.pairs[word]=(mem[word]<<16)|mem[word+1]
 def gate_write(self,u,access,address,size,value,data):
  assert self.current==AUC and address==GATE and size==2
  assert (int.from_bytes(u.mem_read(address,2),'little')^value)&~4==0
  self.gate_writes.append(value)
 def mmio_write(self,u,access,address,size,value,data):
  assert self.current==AUC and size==4 and address in (CONTROL,ADDRESS,DSP_DATA)
  assert not self.pending
  if address==ADDRESS:
   assert value in self.pairs or value-1 in self.edits;self.current_word=value
  elif address==DSP_DATA:
   assert self.current_word-1 in self.edits;self.write_value=value
  else:
   assert value in (1,2)
   if value==1:
    word=self.current_word-1;assert word in self.edits
    assert self.pairs[0x2e42]==self.pairs[0x2e44]==0
    assert self.field('dsp.audio.monitor_writes')==len(self.program_writes)-self.write_base+1
    assert self.write_value in (self.edits[word]['before'],self.edits[word]['after']) or (word==0xe0 and self.write_value==0x10100002)
    self.program_writes.append((word,self.write_value));self.pairs[word]=self.write_value
   self.pending=True
 def mmio_read(self,u,access,address,size,value,data):
  assert self.current==AUC and size==4 and address in (CONTROL,DSP_DATA)
  if address==CONTROL and self.pending:u.mem_write(address,P(0));self.pending=False
  elif address==DSP_DATA:
   assert not self.pending;u.mem_write(address,P(self.pairs[self.current_word&~1]))
 def deliver(self,pid,raw,source):
  ptr=self.signal_next;self.signal_next+=(len(raw)+31)&~31
  self.messages[ptr]=(source,len(raw));self.u.mem_write(ptr,raw)
  self.processes[pid]['queue'].append(ptr);self.pump(pid)
 def connection(self,sub):
  b=bytearray(32);struct.pack_into('<I',b,0,0x41b);b[4]=sub
  struct.pack_into('<I',b,8,0x8001);struct.pack_into('<H',b,16,256);b[18]=1;self.native(bytes(b))
 def text_reply(self,text):
  raw=text.encode();self.native(P(0x8001)+struct.pack('<H',len(raw))+raw)
 def credit(self):
  frames=[b for _,_,b in self.native_sent if b[:4]==P(0x8001)];assert frames
  if len(frames)>self.credited:
   n=struct.unpack_from('<H',frames[-1],4)[0];ack=bytearray(32)
   struct.pack_into('<I',ack,0,0x41b);ack[4]=3;struct.pack_into('<I',ack,8,0x8001);struct.pack_into('<H',ack,12,n)
   self.credited=len(frames);self.native(bytes(ack))
 def connect(self):
  self.register();u=self.u;root=0x4c05c500;common=0x4c05c600;ctx=0x4c05c400
  u.mem_write(0x4c05c278,P(ctx));u.mem_write(ctx+12,P(root))
  u.mem_write(root,P(0x444a8780)+P(common));u.mem_write(root+24,P(0x444a87ec)+P(common));u.mem_write(common,P(root))
  self.native(struct.pack('<4I',0x3e8e,self.service_base()+12,0x12345678,0x220001)+b'abcdef'+bytes([7,33])+bytes(8))
  self.connection(0);self.credit()
  for text in ('+BRSF: 0\r\nOK\r\n','+CIND: ("call",(0,1)),("callsetup",(0-3)),("callheld",(0-2))\r\nOK\r\n','+CIND: 0,0,0\r\nOK\r\n','OK\r\n'):
   self.text_reply(text)
   if text!='OK\r\n':self.credit()
  assert self.field('hf.hf.phase')==5
  table=0x4c05c700;pending=0x4c05c800;device=DATA+0x6000
  u.mem_write(0x4c0ab360,P(table));u.mem_write(table,P(65779)+P(109)+P(self.field('hf.pid'))+P(self.incoming_tag())+P(0))
  u.mem_write(0x4c04b580,P(pending));u.mem_write(pending+12,b'fedcba')
  u.mem_write(0x4c04b408+20,b'abcdef'+struct.pack('<HH',0x123,0xffff));u.mem_write(0x4c04b408+38,b'\1')
  u.mem_write(device,P(0x443d5e08));self.current=65779
  try:assert self.invoke(self.haddr('guard')+104,root+24,device)==0
  finally:self.current=MMI
  self.pump(self.field('hf.pid'));assert not self.forwarded
  self.native(P(0x3e90)+P(self.sco_tag())+bytes(4))
  self.native((P(0x3e92)+P(self.sco_tag())+b'abcdef'+struct.pack('<H',0x234)).ljust(32,b'\0'))
  assert self.field('hf.sco.phase')==2
 def audio_reply(self,close=False,status=0):
  b=bytearray(24);struct.pack_into('<II',b,0,0x3c90 if close else 0x3c8f,self.audio_tag());b[8]=status;b[15:21]=b'\x21\0\0\xff\0\xff'
  if not status:
   self.u.mem_write(0x4c0495c2,bytes([0 if close else 1]))
   if not close:
    self.u.mem_write(0x4c04966f,b'\0\0\xff\xff\xff');self.u.mem_write(0x4c049675,b'\1');self.u.mem_write(0x4c04967c,b'\1')
  self.native(bytes(b),AUC)
 def next_auc(self):
  assert self.auc_index<len(self.auc_requests)
  source,raw=self.auc_requests[self.auc_index];self.auc_index+=1
  return source,raw
 def route_ack(self):
  source,raw=self.next_auc();assert source==self.field('route.pid')
  index,count,value=struct.unpack_from('<3H',raw,10);assert count==1
  if index in (39,40,51):
   addr=0x4c0489e9+(196 if index==51 else 184)
   mask,shift={39:(0xc0,6),40:(0x38,3),51:(4,2)}[index]
   old=self.u.mem_read(addr,1)[0];self.u.mem_write(addr,bytes([(old&~mask)|(value<<shift)]))
  else:
   assert index in (61,62);self.u.mem_write(0x4c048797+index-61,bytes([value<<(2 if index==61 else 0)]))
  self.deliver(source,P(0x3cae)+raw[4:8]+bytes(4),AUC)
 def dsp_ack(self,execute=True,ack=True):
  source,raw=self.next_auc();assert source==self.field('dsp.audio.pid') and raw[10:16]==bytes.fromhex('0d0001000000')
  if execute:
   if self.field('dsp.phase')==2:self.write_base=len(self.program_writes)
   address=DATA+0x7000;self.u.mem_write(address,raw);self.current=AUC
   try:assert self.invoke(0x448faa91,13,address+14,1)==0
   finally:self.current=MMI
  if ack:self.deliver(source,P(0x3cae)+raw[4:8]+bytes(4),AUC)
  return raw
 def talk(self):
  self.connect();self.pump(self.field('pid'),3);self.pump(self.field('hf.pid'))
  assert self.field('phase')==3 and self.field('hf.audio.phase')==1
  self.audio_reply();self.pump(self.field('pid'),3);self.pump(self.field('route.pid'))
  for _ in range(5):self.route_ack()
  assert self.field('route.phase')==2
  self.pump(self.field('pid'),1);self.pump(self.field('dsp.audio.pid'));self.dsp_ack()
  self.pump(self.field('pid'),1);assert self.field('phase')==6
 def sco_closed(self):
  self.native((P(0x3e96)+P(self.sco_tag())+b'abcdef'+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
 def close_transport(self):
  if self.field('hf.sco.phase')!=0:self.sco_closed()
  self.native(P(0x3e93)+P(self.service_base()^0x08000000)+bytes(4));self.connection(1)
  self.native(P(0x3dd1)+P(self.incoming_tag())+bytes(4),0xaaa)
  self.native(P(0x3ec9)+P(self.service_base()+12)+bytes(4))
 def finish(self):
  self.stop();self.pump(self.field('pid'),1);self.pump(self.field('dsp.audio.pid'))
  assert self.field('phase')==7
  self.dsp_ack();self.pump(self.field('pid'),1);self.pump(self.field('route.pid'))
  assert self.field('phase')==8
  self.route_ack();self.pump(self.field('pid'),1);self.pump(self.field('hf.pid'))
  assert self.field('hf.audio.phase')==3
  self.audio_reply(close=True);self.close_transport()
  self.pump(self.field('route.pid'),1)
  for _ in range(4):self.route_ack()
  self.pump(self.field('pid'),3)

class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.blob,cls.names,cls.manifest=build()
 def setUp(self):self.m=Machine(self.blob,self.names,self.manifest)
 def check_done(self,cycles=1):
  m=self.m;self.assertEqual(m.field('phase'),11);self.assertEqual(m.field('error'),0)
  self.assertTrue(m.code_matches());self.assertEqual(len(m.program_writes),149*cycles);self.assertEqual(len(m.port_packets),12*cycles)
  self.assertEqual((m.ports[0x4007],m.ports[0x4008]),(0,0))
  self.assertEqual(m.word(SLOT),ORIGINAL);self.assertEqual(m.word(0x4c05c518),0x444a87ec)
  self.assertEqual(m.field('hf.busy'),0);self.assertEqual(m.field('route.held'),0)
  self.assertEqual(m.field('dsp.audio.monitor_dirty'),0);self.assertFalse(m.messages)
 def test_full_call_restores_DSP_PCM_AUC_SCO_and_service(self):
  m=self.m;m.talk()
  self.assertEqual(len(m.program_writes),74);self.assertEqual(len(m.port_packets),4)
  self.assertTrue(m.code_matches(True));self.assertEqual(m.word(SLOT),ORIGINAL)
  m.finish();self.check_done()
 def test_45_second_call_renews_DSP_lease_without_reapplying_program(self):
  m=self.m;m.talk()
  for _ in range(45):
   self.assertEqual(m.invoke(m.request,OWNER,2),0)
   m.pump(m.field('pid'),10);m.pump(m.field('dsp.audio.pid'),10);m.pump(m.field('route.pid'),4)
   m.run_dsp();self.assertEqual(m.field('phase'),6);self.assertEqual(m.field('dsp.phase'),3)
  self.assertEqual(len(m.program_writes),74);self.assertEqual(len(m.port_packets),4)
  self.assertEqual(len(m.auc_requests),6)
  m.finish();self.check_done()
 def test_erased_screen_times_out_into_ordered_cleanup(self):
  m=self.m;m.talk();m.u.mem_write(CODE,bytes(65536));m.u.ctl_remove_cache(CODE,CODE+65536)
  m.pump(m.field('pid'),30)
  self.assertEqual(m.field('phase'),7)
  self.assertFalse(any(raw[:4]==P(0x3c59) for _,_,raw in m.native_sent))
  m.finish();self.check_done()
 def test_remote_SCO_loss_does_not_release_AUC_before_DSP_restore(self):
  m=self.m;m.talk();m.sco_closed();m.pump(m.field('pid'),1)
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('hf.audio.phase'),2)
  self.assertFalse(any(raw[:4]==P(0x3c59) for _,_,raw in m.native_sent))
  m.finish();self.check_done()
 def test_temporary_second_path_waits_then_restores_without_battery_reset(self):
  m=self.m;m.talk();m.u.mem_write(0x4c0495c2,b'\2')
  m.pump(m.field('pid'),1);m.pump(m.field('dsp.audio.pid'));m.dsp_ack()
  self.assertEqual(m.field('dsp.phase'),7)
  before=len(m.auc_requests)
  m.pump(m.field('pid'),20);m.pump(m.field('dsp.audio.pid'),20);m.pump(m.field('hf.pid'),20)
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('hf.audio.phase'),2)
  self.assertEqual(len(m.auc_requests),before);self.assertEqual(len(m.program_writes),74)
  self.assertFalse(any(raw[:4]==P(0x3c59) for _,_,raw in m.native_sent))
  m.u.mem_write(0x4c0495c2,b'\1');m.pump(m.field('dsp.audio.pid'),3)
  m.finish();self.check_done()
  self.assertEqual(m.dfield('deferrals'),1)
 def shared_path(self):
  m=self.m;own=bytearray(20);own[0]=1;own[1:7]=b'\x21\0\0\xff\0\xff'
  struct.pack_into('<II',own,12,m.audio_tag(),m.field('hf.pid'))
  stock=bytearray(20);stock[0]=1;stock[1:7]=b'\x22\0\1\xff\0\xff'
  struct.pack_into('<II',stock,12,1234,65762)
  m.u.mem_write(0x4c0494f8,bytes(own+stock)+bytes(160));m.u.mem_write(0x4c0495c2,b'\2')
  m.u.mem_write(0x4c04966c+2,b'\1');m.u.mem_write(0x4c04966c+10,b'\1')
 def test_shared_stock_playback_preserves_conversation_and_DSP_until_it_closes(self):
  m=self.m;m.talk();self.shared_path()
  for _ in range(3):
   self.assertEqual(m.invoke(m.request,m.owner,2),0)
   m.pump(m.field('pid'),10);m.pump(m.field('dsp.audio.pid'),10);m.pump(m.field('route.pid'),4)
   m.run_dsp();self.assertEqual(m.field('phase'),6);self.assertEqual(m.field('dsp.phase'),3)
  self.assertEqual(len(m.program_writes),74);self.assertEqual(len(m.port_packets),4)
  m.u.mem_write(0x4c0495c2,b'\1');m.u.mem_write(0x4c04966c+10,b'\0')
  m.pump(m.field('pid'),1)
  self.assertEqual(m.word(m.owner+m.offsets['shared_audio']+16),1)
  m.finish();self.check_done()
 def test_user_stop_during_compatible_playback_defers_restore_but_never_keeps_call_running(self):
  m=self.m;m.talk();self.shared_path();m.pump(m.field('pid'),1)
  self.assertEqual(m.field('phase'),6)
  m.stop();m.pump(m.field('pid'),1);m.pump(m.field('dsp.audio.pid'));m.dsp_ack()
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('dsp.phase'),7)
  self.assertEqual(len(m.program_writes),74)
  m.u.mem_write(0x4c0495c2,b'\1');m.u.mem_write(0x4c04966c+10,b'\0')
  m.pump(m.field('dsp.audio.pid'),3);m.finish();self.check_done()
 def test_late_DSP_stop_ack_blocks_PCM_and_AUC_until_proof(self):
  m=self.m;m.talk();m.stop();m.pump(m.field('pid'),1);m.pump(m.field('dsp.audio.pid'))
  raw=m.dsp_ack(ack=False)
  m.pump(m.field('pid'),20);m.pump(m.field('hf.pid'),20)
  self.assertEqual(m.field('phase'),7);self.assertEqual(m.field('route.touched'),5)
  self.assertEqual(m.field('hf.audio.phase'),2);self.assertNotEqual(m.word(SLOT),ORIGINAL)
  m.deliver(m.field('dsp.audio.pid'),P(0x3cae)+raw[4:8]+bytes(4),AUC)
  m.pump(m.field('pid'),1);m.pump(m.field('route.pid'));m.route_ack()
  m.pump(m.field('pid'),1);m.pump(m.field('hf.pid'));m.audio_reply(close=True);m.close_transport()
  m.pump(m.field('route.pid'),1)
  for _ in range(4):m.route_ack()
  m.pump(m.field('pid'),3);self.check_done()
 def test_unexecuted_DSP_restore_retains_all_hardware_owners(self):
  m=self.m;m.talk();m.skip_restore=True;m.stop();m.pump(m.field('pid'),1);m.pump(m.field('dsp.audio.pid'))
  m.dsp_ack();m.cleanup()
  self.assertEqual(m.field('phase'),12);self.assertEqual(m.field('dsp.phase'),6)
  self.assertEqual(m.field('hf.audio.phase'),2);self.assertEqual(m.field('route.touched'),5)
  count=len(m.auc_requests);writes=len(m.program_writes);m.cleanup()
  self.assertEqual(len(m.auc_requests),count);self.assertEqual(len(m.program_writes),writes)
  self.assertFalse(any(raw[:4] in (P(0x3c59),P(0x3df4)) for _,_,raw in m.native_sent))
 def test_two_calls_reuse_all_processes_with_distinct_native_tags(self):
  m=self.m;m.talk();first=(m.service_base(),m.incoming_tag(),m.sco_tag(),m.audio_tag(),m.dfield('tag'))
  pids=list(m.processes);allocs=len(m.allocated);m.finish();self.check_done()
  m.talk();second=(m.service_base(),m.incoming_tag(),m.sco_tag(),m.audio_tag(),m.dfield('tag'))
  self.assertTrue(all(b>a for a,b in zip(first,second)),(first,second))
  self.assertEqual(list(m.processes),pids);self.assertEqual(len(m.allocated),allocs)
  m.finish();self.check_done(2)
 def test_old_tagged_native_replies_cannot_close_second_call(self):
  m=self.m;m.talk();service,incoming,sco,audio,dsp=m.service_base(),m.incoming_tag(),m.sco_tag(),m.audio_tag(),m.dfield('tag')
  m.finish();m.talk();before=len(m.native_sent)
  m.native(P(0x3ec9)+P(service+12)+bytes(4))
  m.native(P(0x3dd1)+P(incoming)+bytes(4),0xaaa)
  m.native((P(0x3e96)+P(sco)+b'abcdef'+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
  m.native(P(0x3c90)+P(audio)+bytes(16),AUC)
  m.deliver(m.field('dsp.audio.pid'),P(0x3cae)+P(dsp)+bytes(4),AUC)
  m.pump(m.field('pid'),1)
  self.assertEqual(m.field('phase'),6);self.assertEqual(m.field('hf.audio.phase'),2);self.assertEqual(m.field('hf.sco.phase'),2)
  self.assertEqual(len(m.native_sent),before);m.finish();self.check_done(2)
 def test_restart_is_rejected_while_audio_running_or_cleanup_pending(self):
  m=self.m;m.talk();self.assertEqual(m.invoke(m.request,m.owner,3),-1)
  m.stop();m.pump(m.field('pid'),1);self.assertEqual(m.invoke(m.request,m.owner,3),-1)
  m.finish();self.check_done()
 def test_Back_during_rearm_does_not_publish_a_second_service(self):
  m=self.m;m.talk();m.finish();before=len(m.native_sent)
  self.assertEqual(m.invoke(m.request,m.owner,3),0)
  self.assertEqual(m.invoke(m.request,m.owner,3),-1)
  m.stop();m.cleanup()
  self.assertEqual(m.field('phase'),11);self.assertEqual(m.field('error'),0)
  self.assertEqual(len(m.native_sent),before);self.assertEqual(len(m.program_writes),149)
  self.assertEqual(len(m.processes),4);self.assertFalse(m.messages)
 def test_rearm_refuses_lost_terminal_restoration_proof(self):
  m=self.m;m.talk();m.finish();before=len(m.native_sent)
  m.u.mem_write(m.owner+m.offsets['dsp.audio.monitor_dirty'],P(1))
  self.assertEqual(m.invoke(m.request,m.owner,3),0);m.pump(m.field('pid'),1)
  self.assertEqual(m.field('phase'),12);self.assertEqual(m.field('error'),11)
  self.assertEqual(len(m.native_sent),before);self.assertEqual(len(m.program_writes),149)

if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'call-verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
   provider_packages={n:p['package_sha256'] for n,p in Tests.manifest['providers'].items()},
   actual_ARM_providers=True,provider_API_stubs=False,hardware_executed=False,
   modeled=['OSE scheduling','native Bluetooth events','codec state','DSP MMIO and instruction subset']),indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
