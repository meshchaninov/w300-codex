"""Mono-only bounded BT FIFO loopback. Keeps original local FIFO/ACK code.

Generated fixed C55x encodings with stock-byte provenance and a narrow model.
State0 initializes a free BT slot;1 copies8 samples only if RX/TX both ready;
2 requests restoration;3 is restored;4 refused occupied registers.
"""
import hashlib,json,struct,subprocess
from build_dsp_pcm_monitor import ROOT,logical,branch,port_read,store,fnv
from build_dsp_pcm_slot_probe import Code as SlotCode
OUT=ROOT/'build/dsp-pcm-loopback-candidate'
DATA=tuple(range(0xda,0xe2))
class Code(SlotCode):
 def mark(self,value):self.emit(b'\xe6\x31'+bytes([value])+b'\x00\x00\xdd')
 def not_tc_short(self,name):
  self.refs.append((self.pc,name,'not_tc_short'));self.emit(bytes(3))
 def resolve(self):
  normal=[]
  for pc,name,cond in self.refs:
   if cond=='not_tc_short':
    delta=self.labels[name]-(pc+3);assert -128<=delta<=127
    self.code[pc:pc+3]=b'\x04\x74'+struct.pack('b',delta)
   else:normal.append((pc,name,cond))
  self.refs=normal;super().resolve()

def model(code,ports,mem):
 pc=0x185;ar1=ar3=0;tc=False;brc=0;repeat=None;writes=[];reads=[];trace=[]
 for _ in range(200):
  if pc==0x38a:return {'memory':mem,'writes':writes,'FIFO_reads':reads,'trace':trace}
  old=pc;trace.append(pc);b=code[pc:pc+9]
  if b[:2]==b'\xf0\x31':tc=mem[int.from_bytes(b[4:7],'big')]==int.from_bytes(b[2:4],'big');pc+=7
  elif b[0]==0x6d:
   take=tc if b[1]==0x64 else ar1!=0;pc+=4+(int.from_bytes(b[2:4],'big',signed=True) if take else 0)
  elif b[:2]==b'\x04\x74':pc+=3+(int.from_bytes(b[2:3],'big',signed=True) if not tc else 0)
  elif b[0]==6:pc+=3+int.from_bytes(b[1:3],'big',signed=True)
  elif b[0]==0x76 and b[3]==0xb8:ar3=int.from_bytes(b[1:3],'big');pc+=4
  elif b[:2]==b'\xdc\x61' and b[3]==0x99:tc=bool(ports[ar3]&(1<<(b[2]>>4)));pc+=4
  elif b[:3]==b'\xa9\x61\x99':
   if ar3==0x401a:ar1=ports[ar3].pop(0);reads.append(ar1)
   else:ar1=ports[ar3]
   pc+=3
  elif b[:2]==b'\xfb\x61' and b[4]==0x9a:
   assert ar3 in (0x4007,0x4008);ports[ar3]=int.from_bytes(b[2:4],'big');writes.append((ar3,ports[ar3]));pc+=5
  elif b[:3]==b'\xc9\x61\x9a':
   assert ar3==0x4016 and len(ports[ar3])<8;ports[ar3].append(ar1);writes.append((ar3,ar1));pc+=3
  elif b[:2]==b'\xc9\x31':mem[int.from_bytes(b[2:5],'big')]=ar1;pc+=5
  elif b[:2]==b'\xe6\x31':mem[int.from_bytes(b[3:6],'big')]=b[2];pc+=6
  elif b[0]==0x16 and b[2]&15==9:brc=int.from_bytes(b[1:3],'big')>>4;pc+=3
  elif b[0]==0x4a and b[1]&128:repeat=(pc+2,pc+2+(b[1]&127));pc+=2
  else:raise AssertionError((hex(pc),b.hex()))
  if repeat and old==repeat[1]:
   if brc:brc-=1;pc=repeat[0]
   else:repeat=None
 raise AssertionError('unbounded C55x probe')

def main():
 image=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes();o=logical(image)
 for address,hexbytes in ((0x5c5,'160019'),(0x169,'529e'),(0x16b,'4a92'),(0x39b,'6d64fd66'),(0x124,'6d7400fd'),(0x12e45,'6d1900ca'),(0x20f,'fb61ffff9a')):
  assert o[address:address+len(bytes.fromhex(hexbytes))]==bytes.fromhex(hexbytes)
 c=Code(o);c.labels['return']=0x38a;c.at(0x102,'entry');c.jump('dispatch')
 c.at(0x185,'dispatch');c.equal(0xdd,1,'loop');c.equal(0xdd,2,'restore');c.equal(0xdd,0,'guard')
 c.labels['return_trampoline']=c.pc;c.jump('return')
 c.labels['guard']=c.pc;c.emit(port_read(0x4007));c.jump('guard_second');assert c.pc==0x1b3
 c.code[0x1b4:0x1c4]=bytes(16)
 c.at(0x1c4,'loop');c.emit(bytes.fromhex('764003b8dc610099'));c.not_tc_short('return_trampoline')
 c.emit(bytes.fromhex('dc613099'));c.not_tc_short('return_trampoline')
 c.emit(bytes.fromhex('1600794a8b'));c.emit(port_read(0x401a));c.emit(bytes.fromhex('764016b8c9619a'));c.jump('last_sample');assert c.pc==0x1ec
 c.at(0x2e5,'guard_second');c.nonzero('refuse');c.emit(port_read(0x4008));c.nonzero('refuse')
 c.labels['initialize']=c.pc;c.port_write(0x4007,0x3000);c.port_write(0x4008,0x1010);c.mark(1)
 c.labels['last_sample']=c.pc;c.emit(store(0xda))
 c.labels['snapshot']=c.pc
 for port,word in ((0x4007,0xdb),(0x4008,0xdc)):c.emit(port_read(port)+store(word))
 c.jump('return');c.labels['restore']=c.pc;c.port_write(0x4007,0);c.port_write(0x4008,0);c.mark(3);c.jump('snapshot')
 c.labels['refuse']=c.pc;c.mark(4);c.jump('return');assert c.pc==0x350
 c.resolve()
 for lo,hi in ((0x105,0x185),(0x1ec,0x2e5),(0x351,0x400)):assert c.code[lo:hi]==o[lo:hi]
 cases=[]
 for state,p7,p8,status in ((0,0,0,9),(0,1,0,9),(0,0,1,9),(1,0x3000,0x1010,9),(1,0x3000,0x1010,1),(1,0x3000,0x1010,8),(1,0x3000,0x1010,0),(2,0x3000,0x1010,9),(3,0,0,9),(4,1,0,9)):
  mem={x:0 for x in DATA};mem[0xdd]=state;ports={0x4007:p7,0x4008:p8,0x4003:status,0x401a:[0,1,0x7fff,0x8000,0xffff,1234,0xabcd,0x5678],0x4016:[]}
  initial=list(ports[0x401a]);v=model(c.code,ports,mem)
  if state==1 and status==9:assert ports[0x4016]==initial and not ports[0x401a] and mem[0xda]==initial[-1]
  else:assert not v['FIFO_reads'] and not ports[0x4016]
  if state==2:assert mem[0xdd]==3 and mem[0xdb]==mem[0xdc]==0
  if state==0:assert mem[0xdd]==(4 if p7 or p8 else 1)
  cases.append({'state':state,'config_before':[p7,p8],'status':status,'memory_after':mem,'writes':v['writes'],'FIFO_reads':v['FIFO_reads']})
 old=image[0x100:0x400];new=bytes(logical(c.code)[0x100:0x400]);pairs=[]
 for i in range(0,len(old),4):
  if old[i:i+4]!=new[i:i+4]:
   a,b=struct.unpack_from('<HH',old,i);d,e=struct.unpack_from('<HH',new,i);pairs.append({'word':0x80+i//2,'before':a<<16|b,'after':d<<16|e})
 OUT.mkdir(exist_ok=True);(OUT/'image.bin').write_bytes(logical(c.code));(OUT/'original.bin').write_bytes(old);(OUT/'monitor.bin').write_bytes(new)
 text=''
 for start,count in ((0x185,46),(0x1c4,40),(0x2e5,107)):
  text+=subprocess.check_output([str(ROOT/'build/dsp-images/c55-disasm'),str(OUT/'image.bin'),hex(start),str(count),'1','1'],text=True)
 assert 'invalid' not in text and 'mov 0x007, brc0' in text
 (OUT/'loopback.c55x.txt').write_text(text)
 header=[f'#define PCM_MONITOR_PAIRS {len(pairs)}u',f'#define PCM_MONITOR_FNV 0x{fnv(new):08x}u','static const u32 pcm_monitor_edits[][3]={']+['{0x%x,0x%08x,0x%08x},'%(p['word'],p['before'],p['after']) for p in pairs]+['};']
 (OUT/'pcm_monitor_image.h').write_text('\n'.join(header)+'\n')
 report={'hardware_executed':False,'full_DSP_emulation':False,'model_cases':cases,'labels':c.labels,'changed_pairs':pairs,'candidate_FNV':fnv(new),'candidate_sha256':hashlib.sha256(new).hexdigest(),'FIFO_burst_samples':8,'local_FIFO_code_unchanged':True,'data_words':DATA,'primary_reference':'https://www.ti.com/lit/ug/spru374g/spru374g.pdf','reference_sections':['5-398..5-400 RPTBLOCAL: BRC0+1 and last instruction start','MOV K12 to repeat control register']}
 (ROOT/'research/w300-dsp-pcm-loopback-candidate.json').write_text(json.dumps(report,indent=2)+'\n');print(len(pairs),'fixed pairs;10 narrow DSP model cases;NOT installed')
if __name__=='__main__':main()
