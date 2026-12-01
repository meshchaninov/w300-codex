"""Stop each stock BT request dispatch at its first debug log, offline.

No request handler is allowed to allocate/send or touch a controller. This
maps request signal IDs to the firmware's own diagnostic names.
"""
import json,struct,hashlib
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1];BASE=0x44140000
def main():
    raw=(ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);u.mem_map(BASE,(len(raw)+4095)&~4095);u.mem_write(BASE,raw)
    for addr,size in ((0x100000,0x10000),(0x4c022000,0x1000),(0x4c04b000,0x1000)):u.mem_map(addr,size)
    u.mem_write(0x4c022e01,b'\1');out=[];captured=[]
    def hook(u,a,size,data):
        if a==0x44bfe668:
            p=u.reg_read(UC_ARM_REG_R0);captured.append(bytes(u.mem_read(p,180)).split(b'\0')[0].decode());u.emu_stop();return
        if a==0x44ca6270:result=0x1234
        elif a==0x44c47514:
            p=u.reg_read(UC_ARM_REG_R0);q=u.reg_read(UC_ARM_REG_R1);u.mem_write(q,bytes(u.mem_read(p+4,4)));result=0
        elif a==0x4494732c:result=0 # diagnostic bookkeeping only
        elif 0x449473d4<=a<0x4494907c:return
        else:captured.append('STOP before external call '+hex(a));u.emu_stop();return
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    for signal in range(0x3dea,0x3e26):
        captured.clear();u.mem_write(0x100000,struct.pack('<I',0x100100))
        u.mem_write(0x100100,struct.pack('<II',signal,0x43440001)+bytes(2040))
        u.reg_write(UC_ARM_REG_R0,0x100000);u.reg_write(UC_ARM_REG_SP,0x10e000);u.reg_write(UC_ARM_REG_LR,0x10f001)
        u.emu_start(0x449473d5,0x10f000,count=2000)
        out.append({'signal':hex(signal),'name':captured[0] if captured else 'no log'})
    path=ROOT/'research/w300-bt-request-names.json';path.write_text(json.dumps(out,indent=2)+'\n')
    for row in out:print(row['signal'],row['name'].strip())
if __name__=='__main__':main()
