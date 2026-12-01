"""Execute acquired controller FD10 handler; no handset I/O."""
import json,struct,hashlib
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1];ROM=(ROOT/'build/bt-controller-rom/sparse.bin').read_bytes();MASK=(ROOT/'build/bt-controller-rom/valid.bin').read_bytes()
assert all(MASK[0x23c28:0x23c8c])
def execute(address,count=64,size=5):
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);u.mem_map(0,0x48000);u.mem_write(0,ROM);u.mem_map(0x1000000,0x10000);u.mem_map(0x50000,4096)
 sp=0x1009800;params=0x1000100;length=0x1000200;status=length+4;out=0x1000300
 u.mem_write(params,struct.pack('<IB',address,count));u.mem_write(sp,struct.pack('<II',status,out));u.mem_write(length,b'\xee'*8)
 for r,v in ((UC_ARM_REG_R0,size),(UC_ARM_REG_R1,params),(UC_ARM_REG_R2,0),(UC_ARM_REG_R3,length),(UC_ARM_REG_SP,sp),(UC_ARM_REG_LR,0x50001)):u.reg_write(r,v)
 copies=[]
 def hook(u,a,size,data):
  if a==0x50000:u.emu_stop();return
  if a==0x81a8:
   dst,src,n=[u.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
   copies.append([dst,src,n]);u.mem_write(dst,bytes(u.mem_read(src,n)));u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  assert 0x23c28<=a<0x23c84,hex(a)
 u.hook_add(UC_HOOK_CODE,hook);u.emu_start(0x23c29,0x50000,count=10000)
 return {'address':hex(address),'count':count,'parameter_bytes':size,'status':u.mem_read(status,1)[0],'length':u.mem_read(length,1)[0],'copies':copies,'data':bytes(u.mem_read(out,count)).hex()}
def main():
 cases=[]
 for addr,count,size,expected in [(0,64,5,0),(0x47fbc,64,5,0),(0x47fc0,64,5,17),(0x010004d8,64,5,0),(0x01114014,64,5,17),(0,252,5,18),(0,64,4,18)]:
  r=execute(addr,count,size);assert r['status']==expected,r
  if expected==0:assert r['length']==count and len(r['copies'])==1
  else:assert not r['copies']
  if addr==0 and expected==0:assert bytes.fromhex(r['data'])==ROM[:count]
  cases.append(r)
 report={'passed':True,'cases':cases,'ROM_handler':'0x23c29','registration':'0x10962 sets OCF0x110 to pointer at0x10a78=0x23c29','opcode':'FD10','parameters':'u32le address, u8 count <=251','response':'u8 status, count raw bytes','ROM_bound':'address+count <=0x47fff','RAM_bound':'address>=0x01000000 and address+count<=0x01009fff','handler_sha256':hashlib.sha256(ROM[0x23c28:0x23c8c]).hexdigest(),'copy_primitive_mocked':True,'hardware_execution':False}
 (ROOT/'research/w300-bt-read-memory-abi.json').write_text(json.dumps(report,indent=2)+'\n');print('Native controller FD10 cases passed:',len(cases))
if __name__=='__main__':main()
