"""Fixed C55x second-slot probe. No FIFO accesses and no Bluetooth IRQ enable.

Runs only with the base mono local handler. Both original BT config registers
must read zero. Mode1 restores them; marker2 proves completed restoration.
"""
import json,struct,hashlib,subprocess
from build_dsp_pcm_monitor import ROOT,logical,branch,port_read,store,fnv
OUT=ROOT/'build/dsp-pcm-slot-candidate'
DATA=(0xd8,0xd9,0xda,0xdb,0xdc,0xdd,0xde,0xdf)
class Code:
 def __init__(self,original):self.code=bytearray(original);self.pc=0;self.labels={};self.refs=[]
 def at(self,pc,name):self.pc=pc;self.labels[name]=pc
 def emit(self,b):self.code[self.pc:self.pc+len(b)]=b;self.pc+=len(b)
 def jump(self,name):self.refs.append((self.pc,name,False));self.emit(bytes(3))
 def equal(self,word,value,name):
  self.emit(b'\xf0\x31'+struct.pack('>H',value)+word.to_bytes(3,'big'))
  self.refs.append((self.pc,name,True));self.emit(bytes(4))
 def nonzero(self,name):self.refs.append((self.pc,name,'ar1'));self.emit(bytes(4))
 def mark(self,value):self.emit(b'\xe6\x31'+bytes([value])+b'\x00\x00\xdb')
 def port_write(self,port,value):self.emit(b'\x76'+struct.pack('>H',port)+b'\xb8\xfb\x61'+struct.pack('>H',value)+b'\x9a')
 def resolve(self):
  for pc,name,cond in self.refs:
   target=self.labels[name]
   b=(b'\x6d'+(b'\x09' if cond=='ar1' else b'\x64')+struct.pack('>h',target-(pc+4))) if cond else branch(pc,target)
   # ar1 nonzero is condition19, ar1 zero is09.
   if cond=='ar1':b=b'\x6d\x19'+b[2:]
   self.code[pc:pc+len(b)]=b

def model(code,ports,mode,marker):
 pc=0x185;ar1=ar3=0;tc=False;mem={x:0 for x in DATA};mem[0xdc]=mode;mem[0xdb]=marker;writes=[]
 for _ in range(100):
  if pc==0x38a:return mem,writes
  b=code[pc:pc+9]
  if b[:2]==b'\xf0\x31':tc=mem[int.from_bytes(b[4:7],'big')]==int.from_bytes(b[2:4],'big');pc+=7
  elif b[0]==0x6d:
   take=tc if b[1]==0x64 else ar1!=0
   pc+=4+(int.from_bytes(b[2:4],'big',signed=True) if take else 0)
  elif b[0]==6:pc+=3+int.from_bytes(b[1:3],'big',signed=True)
  elif b[0]==0x76 and b[3]==0xb8:ar3=int.from_bytes(b[1:3],'big');pc+=4
  elif b[:3]==b'\xa9\x61\x99':ar1=ports[ar3];pc+=3
  elif b[:2]==b'\xfb\x61' and b[4]==0x9a:
   assert ar3 in (0x4007,0x4008);ports[ar3]=int.from_bytes(b[2:4],'big');writes.append((ar3,ports[ar3]));pc+=5
  elif b[:2]==b'\xc9\x31':mem[int.from_bytes(b[2:5],'big')]=ar1;pc+=5
  elif b[:2]==b'\xe6\x31':mem[int.from_bytes(b[3:6],'big')]=b[2];pc+=6
  else:raise AssertionError((hex(pc),b.hex()))
 raise AssertionError('unbounded probe')

def main():
 image=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes();original=logical(image)
 assert original[0x12e45:0x12e49]==bytes.fromhex('6d1900ca')
 assert original[0x39b:0x39f]==bytes.fromhex('6d64fd66')
 assert original[0x20f:0x214]==bytes.fromhex('fb61ffff9a')
 assert original[0x11d:0x124]==bytes.fromhex('f0310001002e45')
 c=Code(original);c.labels['return']=0x38a
 c.at(0x102,'entry');c.jump('dispatch')
 c.at(0x185,'dispatch');c.equal(0xdb,2,'return');c.equal(0xdc,1,'restore');c.equal(0xdb,1,'snapshot');c.jump('guard');assert c.pc<=0x1b0
 c.code[0x1b0:0x1c0]=bytes(16)
 c.at(0x1c4,'guard');c.emit(port_read(0x4007));c.nonzero('refuse');c.emit(port_read(0x4008));c.nonzero('refuse');c.jump('initialize');assert c.pc<=0x1ec
 c.at(0x2e5,'initialize');c.port_write(0x4007,0x3000);c.port_write(0x4008,0x1010);c.mark(1)
 c.labels['snapshot']=c.pc
 for p,w in zip((0x4003,0x4007,0x4008),DATA):c.emit(port_read(p)+store(w))
 c.jump('return');c.labels['restore']=c.pc;c.port_write(0x4007,0);c.port_write(0x4008,0);c.mark(2);c.jump('snapshot')
 c.labels['refuse']=c.pc;c.mark(3);c.jump('return');assert c.pc<=0x351
 c.resolve()
 for lo,hi in ((0x105,0x185),(0x1c0,0x1c4),(0x1ec,0x2e5),(0x351,0x400)):assert c.code[lo:hi]==original[lo:hi]
 cases=[]
 for mode,marker,p7,p8,status in ((0,0,0,0,0x4a49),(0,1,0x3000,0x1010,0x4b49),(1,1,0x3000,0x1010,0x4a48),(0,2,0,0,0),(0,0,1,0,0),(0,0,0,1,0)):
  ports={0x4007:p7,0x4008:p8,0x4003:status};mem,writes=model(c.code,ports,mode,marker)
  if mode==1:assert mem[0xdb]==2 and ports[0x4007]==ports[0x4008]==0
  elif marker==0 and (p7 or p8):assert not writes and mem[0xdb]==3
  elif marker==0:assert writes==[(0x4007,0x3000),(0x4008,0x1010)] and mem[0xdb]==1
  else:assert not writes
  cases.append({'mode':mode,'marker':marker,'initial_config':[p7,p8],'writes':writes,'data':mem})
 old=image[0x100:0x400];new=bytes(logical(c.code)[0x100:0x400]);pairs=[]
 for i in range(0,len(old),4):
  if old[i:i+4]!=new[i:i+4]:
   a,b=struct.unpack_from('<HH',old,i);d,e=struct.unpack_from('<HH',new,i);pairs.append({'word':0x80+i//2,'before':a<<16|b,'after':d<<16|e})
 assert all(w in [p['word'] for p in pairs] for w in (0xd8,0xda,0xdc,0xde))
 OUT.mkdir(exist_ok=True);(OUT/'image.bin').write_bytes(logical(c.code));(OUT/'original.bin').write_bytes(old);(OUT/'monitor.bin').write_bytes(new)
 decoded=''
 for start,count in ((0x185,36),(0x1c4,25),(0x2e5,c.pc-0x2e5)):
  decoded+=subprocess.check_output([str(ROOT/'build/dsp-images/c55-disasm'),str(OUT/'image.bin'),hex(start),str(count),'1','1'],text=True)
 assert 'invalid' not in decoded
 (OUT/'slot.c55x.txt').write_text(decoded)
 header=['/* Fixed mono second-slot diagnostic. */',f'#define PCM_MONITOR_PAIRS {len(pairs)}u',f'#define PCM_MONITOR_FNV 0x{fnv(new):08x}u','static const u32 pcm_monitor_edits[][3]={']+['{0x%x,0x%08x,0x%08x},'%(p['word'],p['before'],p['after']) for p in pairs]+['};']
 (OUT/'pcm_monitor_image.h').write_text('\n'.join(header)+'\n')
 report={'installed':False,'hardware_executed':False,'full_DSP_emulation':False,'model_cases':cases,'labels':c.labels,'changed_pairs':pairs,'candidate_FNV':fnv(new),'original_FNV':fnv(old),'candidate_sha256':hashlib.sha256(new).hexdigest(),'IO_writes':[0x4007,0x4008],'FIFO_accesses':False,'interrupt_masks_unchanged':True,'global_bank_selector_unchanged':True}
 (ROOT/'research/w300-dsp-pcm-slot-candidate.json').write_text(json.dumps(report,indent=2)+'\n');print(len(pairs),'fixed pairs; six modeled state transitions; NOT installed')
if __name__=='__main__':main()
