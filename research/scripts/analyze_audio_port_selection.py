"""Stock logical endpoint -> DSP port selection, offline; no hardware access.

Allocators/gain/postprocessing are mocked. Endpoint branches and port-gate
functions execute original ARM. Equal port numbers do not prove a bridge.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1];BASE=0x44140000;STACK=0x10e000;STOP=0x110000
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
def main():
 raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);n=(len(raw)+4095)&~4095
 u.mem_map(BASE,n);u.mem_write(BASE,raw);u.mem_protect(BASE,n,UC_PROT_READ|UC_PROT_EXEC)
 u.mem_map(0x100000,0x11000);u.mem_map(0x4c049000,4096)
 calls=[];recipes=[]
 def hook(u,a,size,data):
  r=[u.reg_read(x) for x in REGS];result=0
  if a in (0x448fd3d8,0x448fd44c):u.mem_write(r[1],b'\0')
  elif a in (0x448febbc,0x448feb5c):result=0xfffffff7
  elif a in (0x448fdcb8,0x448fe3f0,0x448fe084):pass
  elif a==0x449006cc:calls.append(r[:3])
  elif a==0x44901318:recipes.append(r[0])
  elif a in (0x449003c4,0x448fdc94):pass
  elif (0x448fd07c<=a<0x448fd3d8 or 0x448fdd08<=a<0x448fdd34 or
        0x448fe4dc<=a<0x448fe534 or 0x448fc484<=a<0x448fc530):return
  else:raise AssertionError(hex(a))
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 u.hook_add(UC_HOOK_CODE,hook)
 def invoke(entry,args):
  for reg,v in zip(REGS,(*args,0,0)[:4]):u.reg_write(reg,v&0xffffffff)
  u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
  u.emu_start(entry|1,STOP,count=3000)
  assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
  return u.reg_read(UC_ARM_REG_R0)
 rows=[]
 for kind,entry,logical in [('source',0x448fd198,-3),('source',0x448fd198,-4),('sink',0x448fd07c,-2),('sink',0x448fd07c,-4)]:
  u.mem_write(0x4c049000,bytes(4096));u.mem_write(0x4c04966f,b'\xff'*5);u.mem_write(0x4c049674,b'\2')
  calls.clear();assert invoke(entry,(logical,0x100000))==0
  assert calls==[[0 if kind=='source' else 1,0,1]],calls
  rows.append(dict(kind=kind,logical=logical,slot=0,DSP_command_arguments=calls[:]))
 releases=[]
 for kind,entry,field in [('source',0x448fd350,3),('source',0x448fd350,6),
                          ('sink',0x448fd24c,4),('sink',0x448fd24c,5),('sink',0x448fd24c,7)]:
  for slot in (0,3):
   u.mem_write(0x4c049000,bytes(4096));u.mem_write(0x4c04966f,b'\xff'*5)
   u.mem_write(0x4c04966c,bytes([6,4]));u.mem_write(0x4c04966c+field,bytes([slot]))
   u.mem_write(0x4c049674,b'\2')
   u.mem_write(0x4c04966c+(9+slot if kind=='source' else 16+7*slot),b'\1')
   calls.clear();assert invoke(entry,(slot,))==0
   assert calls==[[0 if kind=='source' else 1,slot,0]],calls
   assert bytes(u.mem_read(0x4c04966c+field,1))==b'\xff'
   releases.append(dict(kind=kind,logical_slot_field=field,slot=slot,DSP_command_arguments=calls[:]))
 modes=[]
 for flag in (0,1):
  for frequency in (0,1,2,3):
   for stereo in (0,1):
    u.mem_write(0x4c0495db,bytes([flag]));recipes.clear()
    assert invoke(0x448fc484,(frequency,stereo))==1
    expected=[0,8] if flag else [[0],[2],[4+stereo],[6+stereo]][frequency]
    assert recipes==expected,(flag,frequency,stereo,recipes)
    modes.append(dict(BT_flag=flag,frequency=frequency,stereo=stereo,recipes=recipes[:]))
 report=dict(MAIN_sha256=SHA,hardware_executed=False,endpoint_cases=rows,release_cases=releases,mode_cases=modes,
  finding='CORRECTION: DSP 0902/0904 third field is 1 on allocation and 0 on release of both local and BT endpoints. It is enable-like, not evidence that they select the same physical port. The second field is the allocated channel index. BT global flag selects config0 then config8; simultaneous PCM routing remains unresolved.',
  next_hypothesis='A DSP bridge might use separate PCM time slots on the shared bus. Mode0 config uses words3010/1010 at snapshot10/12; mode8 uses3000/1010 at6/8. Slot/bit interpretation and simultaneous configuration are unverified. No merged recipe is sent.',
  mocked=['slot allocation','gain getters/setters','postprocessing','DSP command transport','codec sample-rate selection'])
 (ROOT/'research/w300-audio-port-selection.json').write_text(json.dumps(report,indent=2)+'\n')
 print('4 allocation,10 release and16 configuration-selector cases passed; no hardware IO')
if __name__=='__main__':main()
