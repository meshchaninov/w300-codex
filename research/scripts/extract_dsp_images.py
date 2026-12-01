"""Extract inline DSP blocks and compare with original ARM loader execution.

Only emulates loader44a3234c. No handset accesses; MMIO gates are fake and
copy44ce2734 is intercepted. Target addresses remain DSP word addresses.
"""
import json,hashlib,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_SP,UC_ARM_REG_LR
ROOT=Path(__file__).resolve().parents[1];BASE=0x44140000
SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
STARTS=(0x443e66cc,0x443ef502,0x44582728,0x4458d662,0x44599ed6,0x445a0976,0x445a9a10,0x445b2fa6)
OUT=ROOT/'build/dsp-images'
def parse(raw,start):
 p=start-BASE;assert raw[p:p+4]!=b'\x9c'*4;p+=8;rows=[]
 for _ in range(512):
  n,=struct.unpack_from('<H',raw,p);p+=2
  if not n:return rows,p+BASE
  hi,lo=struct.unpack_from('<HH',raw,p);p+=4;addr=(hi<<16)|lo
  assert p+2*n<=len(raw) and addr+n<=0x100000
  rows.append({'word_address':addr,'words':n,'MAIN_address':p+BASE,'data':raw[p:p+2*n]});p+=2*n
 raise ValueError('No terminator')
def native(raw,start):
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);n=(len(raw)+4095)&~4095
 u.mem_map(BASE,n);u.mem_write(BASE,raw);u.mem_protect(BASE,n,UC_PROT_READ|UC_PROT_EXEC)
 u.mem_map(0x100000,0x11000);u.mem_map(0xf9090000,4096)
 rows=[]
 def hook(u,a,size,data):
  if a==0x44ce2734:
   addr=u.reg_read(UC_ARM_REG_R0);count=u.reg_read(UC_ARM_REG_R1);ptr=u.reg_read(UC_ARM_REG_R2)
   assert count<=65535 and BASE<=ptr<BASE+len(raw)
   rows.append({'word_address':addr,'words':count,'MAIN_address':ptr,'data':bytes(u.mem_read(ptr,2*count))})
   u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
  else:assert 0x44a3234c<=a<0x44a323b4,hex(a)
 u.hook_add(UC_HOOK_CODE,hook);u.reg_write(UC_ARM_REG_R0,start);u.reg_write(UC_ARM_REG_SP,0x10e000);u.reg_write(UC_ARM_REG_LR,0x110001)
 u.emu_start(0x44a3234d,0x110000,count=20000)
 assert u.reg_read(UC_ARM_REG_PC)==0x110000 and u.reg_read(UC_ARM_REG_R0)==0
 assert bytes(u.mem_read(0xf9090014,2))==b'\0\0'
 return rows
if __name__=='__main__':
 raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA;OUT.mkdir(exist_ok=True)
 report={'MAIN_sha256':SHA,'hardware_executed':False,'original_ARM_loader_executed':True,'DSP_architecture':'C55x candidate; validate instruction stream before interpreting','images':[]}
 for start in STARTS:
  rows,end=parse(raw,start);assert native(raw,start)==rows
  length=max(r['word_address']+r['words'] for r in rows)*2;image=bytearray(length);valid=bytearray(length);overlap=0
  for row in rows:
   a=row['word_address']*2;data=row['data']
   for i,v in enumerate(data):
    if valid[a+i]:overlap+=1
    image[a+i]=v;valid[a+i]=1
  stem=f'{start:08x}';(OUT/(stem+'.bin')).write_bytes(image);(OUT/(stem+'.valid')).write_bytes(valid)
  report['images'].append({'MAIN_start':start,'MAIN_end':end,'data_bytes':sum(2*r['words'] for r in rows),'overlap_bytes_last_block_wins':overlap,'sha256':hashlib.sha256(image).hexdigest(),'sections':[{k:v for k,v in r.items() if k!='data'} for r in rows]})
 (OUT/'index.json').write_text(json.dumps(report,indent=2)+'\n')
 print('Original ARM loader agrees with extraction for',len(STARTS),'DSP images;',sum(len(x['sections']) for x in report['images']),'sections')
