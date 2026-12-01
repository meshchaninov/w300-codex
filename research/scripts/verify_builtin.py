"""Execute built-in native code with mocked firmware UI APIs (not a UI test)."""
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import *
from build_builtin import OUT, BASE

code=(OUT/'CodexBuiltin.bin').read_bytes()
results=[]
for event in (None,0,1,2,3):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    u.mem_map(BASE,4096);u.mem_write(BASE,code)
    u.mem_map(0x45286000,4096);u.mem_map(0x454bb000,4096)
    u.mem_map(0x100000,8192)
    stop=0x101000; stack=0x100f00; ctx=0x100000
    u.reg_write(UC_ARM_REG_SP,stack);u.reg_write(UC_ARM_REG_LR,stop|1)
    u.reg_write(UC_ARM_REG_R0,ctx if event is not None else 0)
    data=bytearray(56)
    data[10]=event or 0
    u.mem_write(ctx,bytes(data))
    saved=[UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
           UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11]
    for i,r in enumerate(saved):u.reg_write(r,0xa000+i)
    calls=[]
    def hook(m,a,size,_):
        if a not in (0x45286a44,0x454bb6e8):return
        regs=[m.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        assert m.reg_read(UC_ARM_REG_SP)%8==0
        if a==0x45286a44:
            assert regs[1:3]==[0,0xffff]
            assert bytes(m.mem_read(regs[0],34)).decode('utf-16le')=='Hello from Codex\0'
            result=0x123456
        else:
            assert regs==[0x6fffffff,0x123456,0xffff,1]
            assert bytes(m.mem_read(m.reg_read(UC_ARM_REG_SP),8))==bytes(8)
            result=0
        calls.append(hex(a))
        for r in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(r,0xdeadbeef)
        m.reg_write(UC_ARM_REG_R0,result)
        m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    u.emu_start(BASE|1,stop,count=200)
    assert u.reg_read(UC_ARM_REG_PC)==stop
    assert u.reg_read(UC_ARM_REG_SP)==stack
    for i,r in enumerate(saved):assert u.reg_read(r)==0xa000+i
    if event==0:assert calls==['0x45286a44','0x454bb6e8']
    else:assert calls==[]
    if event==2:data[20]=1
    assert bytes(u.mem_read(ctx,56))==bytes(data)
    results.append({'event':event,'passed':True,'calls':calls})
report={'test':'Thumb emulation with mocked firmware APIs','cases':results,'real_phone_ui_verified':False}
(OUT/'builtin-emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
