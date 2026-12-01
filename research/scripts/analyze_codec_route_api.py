"""Verify four native AUC route parameters without taking APF ownership.

Runs the original generic setter, codec setter and field dispatcher. Codec
bus, commit and power-status boundary are mocked. No handset access.
"""
import hashlib,json,struct
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT,BASE,SHA

FIELDS=((39,'TXGC',0xc5,0xc0,6,2),(40,'MIC1_TXGAIN',0xc5,0x38,3,2),
        (61,'BEARP_INSEL',0xcc,0x0c,2,1),(62,'BEARN_INSEL',0xcc,0x03,0,2))

def main():
 raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);n=(len(raw)+4095)&~4095
 u.mem_map(BASE,n);u.mem_write(BASE,raw);u.mem_protect(BASE,n,UC_PROT_READ|UC_PROT_EXEC)
 u.mem_map(0x100000,0x20000);u.mem_map(0x4c048000,0x3000)
 u.mem_write(0x4c04a748,struct.pack('<I',0x448fc949))
 owner_fixture=bytes.fromhex('0100785634120000887766554433')
 u.mem_write(0x4c0495ca,owner_fixture)
 regs={};writes=[];commits=[];events=[];powers=[]
 def hook(u,a,size,data):
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)];result=0
  if a==0x44a91690:
   assert r[0] in (0xc5,0xcc)
   writes.append(tuple(r));regs[r[0]]=(regs[r[0]]&~r[1])|(r[2]&r[1])
  elif a==0x449002e8:commits.append(1)
  elif a==0x449004e4:result=powers.pop(0)
  elif a==0x448fc948:events.append(bytes(u.mem_read(r[0],2)));result=1
  elif (0x448faa18<=a<0x448faa34 or 0x448faa90<=a<0x448faaec or
        0x448fad94<=a<0x448fadc0 or 0x448ff6a4<=a<0x448ff6ee or 0x448ff768<=a<0x448ffbde or
        0x4490ca04<=a<0x4490ca58 or 0x44900500<=a<0x44900508):return
  else:raise AssertionError('Unexpected native dependency '+hex(a))
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 u.hook_add(UC_HOOK_CODE,hook);checks=0
 for before,after in ((0,0),(1,1),(0,1)):
  regs.clear();regs.update({0xc5:0x20,0xcc:0x50})
  baseline=dict(regs)
  originals=[(regs[reg]&mask)>>shift for _,_,reg,mask,shift,_ in FIELDS]
  for restoring in (False,True):
   for i,(index,name,reg,mask,shift,target) in enumerate(FIELDS):
    value=originals[i] if restoring else target
    powers[:]=[before,after]+([after] if before!=after else [])
    writes.clear();commits.clear();events.clear()
    u.mem_write(0x101000,struct.pack('<H',value));u.reg_write(UC_ARM_REG_R0,index)
    u.reg_write(UC_ARM_REG_R1,0x101000);u.reg_write(UC_ARM_REG_R2,1)
    u.reg_write(UC_ARM_REG_SP,0x11e000);u.reg_write(UC_ARM_REG_LR,0x11f001)
    u.emu_start(0x448faa91,0x11f000,count=2000)
    assert u.reg_read(UC_ARM_REG_PC)==0x11f000 and u.reg_read(UC_ARM_REG_SP)==0x11e000
    expected_writes=[(reg,mask,value<<shift)] if reg==0xc5 else []
    assert u.reg_read(UC_ARM_REG_R0)==0 and writes==expected_writes and len(commits)==1, (index,value,u.reg_read(UC_ARM_REG_R0),writes,len(commits))
    if reg==0xcc:
     assert bytes(u.mem_read(0x4c048797+(index-61),1))==bytes([value<<shift])
    assert events==([bytes([3,after])] if before!=after else []) and not powers
    assert bytes(u.mem_read(0x4c0495ca,len(owner_fixture)))==owner_fixture
    checks+=1
   assert regs==(baseline if restoring else {0xc5:0x90,0xcc:0x50})
   assert bytes(u.mem_read(0x4c048797,2))==(b'\0\0' if restoring else b'\4\2')
 report=dict(MAIN_sha256=SHA,hardware_executed=False,original_ARM_setter_cases=checks,
  AUC_generic_setter='0x448faa91',native_codec_commit='0x449002e9',notification_owner_unchanged=True,
  fields=[dict(index=i,name=n,register=hex(r),mask=hex(m),shift=s,target=v) for i,n,r,m,s,v in FIELDS],
  baseline_cache={'C5':'20','CC':'50'},direct_candidate_cache={'C5':'90','CC':'50'},
  candidate_deferred_BEARP_BEARN_bytes='0402',expected_CC_after_real_commit='56',
  APF_not_replaced=True,paired_field_restore_verified_offline=True,
  power_status_change_emits_native_callback={'event':3,'value':'new native power-status value'},
  limitation='Commit, physical register bus and power status mocked. BEARP/N selectors are staged in native state offsets0/1, not written directly; real commit applies them only when output is active. No physical audio or DSP-state guarantee. Native callback must remain installed; live readback and bounded DSP check still required.')
 p=ROOT/'research/w300-codec-route-api.json';p.write_text(json.dumps(report,indent=2)+'\n')
 print(checks,'native route setter cases passed; native APF owner untouched; masked fields restored')

if __name__=='__main__':main()
