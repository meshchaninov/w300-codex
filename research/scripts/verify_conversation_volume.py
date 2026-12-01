"""Exact W300 service-test volume wrappers and controller toggle, offline.

Executes the real getters/setters and toggle, mocks hardware refresh,
settings notification, Book lookup/page transition. Does not prove sound.
"""
import json,struct
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import *
from build_conversation_probe import ROOT,sha
raw=(ROOT/'build/main.raw').read_bytes()
assert sha(raw)=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);u.mem_map(0x44140000,(len(raw)+4095)&~4095);u.mem_write(0x44140000,raw)
u.mem_map(0x4c0de000,4096);u.mem_map(0x100000,0x11000)
BOOK,OUT,SP,STOP=0x100000,0x101000,0x10f000,0x110000
updates=[];pages=[]
def hook(m,a,size,_):
    r=[m.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
    if a==0x453e0d40:updates.append('refresh');result=0
    elif a==0x453df11c:assert r[:2] in ([3,30],[3,25]);updates.append(tuple(r[:2]));result=0
    elif a==0x45227570:assert r[0]==0x455cba29;result=BOOK
    elif a==0x45227a38:assert r[:2]==[BOOK,0x44564064];pages.append(r[1]);result=0
    else:return
    for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(reg,0xdeadbeef)
    m.reg_write(UC_ARM_REG_R0,result);m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
u.hook_add(UC_HOOK_CODE,hook)
def call(a,*args):
    u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
    for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args):u.reg_write(reg,v)
    u.emu_start(a|1,STOP,count=10000)
    assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
    return u.reg_read(UC_ARM_REG_R0)
u.mem_write(0x4c0dee3c,bytes([13,4,25])+bytes(8))
assert call(0x45012778,0x102000,3,OUT)==0
assert bytes(u.mem_read(OUT,1))==b'\x19'
assert call(0x45012768,0x102000,3,30)==0
assert bytes(u.mem_read(0x4c0dee3c,3))==bytes([13,4,30])
assert updates==['refresh',(3,30)]
call(0x450e2714,1);assert bytes(u.mem_read(BOOK+32,1))==b'\x01' and len(pages)==1
call(0x45012768,0x102000,3,25);call(0x450e2714,0)
assert bytes(u.mem_read(0x4c0dee3c,3))==bytes([13,4,25])
assert bytes(u.mem_read(BOOK+32,1))==b'\0' and len(pages)==1
# Exact stock test uses level30 before Play, not maximum33.
assert raw[0x45033ef6-0x44140000:0x45033ef8-0x44140000]==b'\x1e\x20'
report={'cases':[{'name':x,'passed':True} for x in ('read_saved_media_level','set_media_only_and_refresh','toggle_controller_and_restore','restore_original_media_level')],
    'main_sha256':sha(raw),'real_firmware_wrappers_executed':True,'hardware_and_notifications_mocked':True,
    'stock_initial_level':30,'stock_enter':hex(0x45033e88),'stock_exit':hex(0x450340cc),'hardware_sound_verified':False}
(ROOT/'reports/conversation-volume-emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('Exact MAIN volume/control: 4 checks passed; hardware backend mocked.')
