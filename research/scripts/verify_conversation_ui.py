"""Execute exact MAIN UI setters and recorder event translation, offline.

Leaf text release, display lookup and drawing are mocked. Crucially the
setters/translator themselves are real firmware, not our old API-name mocks.
"""
import json, struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import *
from build_conversation_probe import ROOT, sha
from se_mod import preflight

preflight()
raw=(ROOT/'build/main.raw').read_bytes()
assert sha(raw)=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
u.mem_map(0x44140000,(len(raw)+4095)&~4095);u.mem_write(0x44140000,raw)
u.mem_map(0x100000,0x11000)
GUI,DISP,LIST,CHILD,EVENT,SP,STOP=0x100000,0x101000,0x102000,0x103000,0x104000,0x10f000,0x110000
P=lambda x:struct.pack('<I',x)
freed=[];draws=[]
u.mem_write(DISP+4,P(0xef1d67d1));u.mem_write(DISP+34,b'\x05')
u.mem_write(DISP+100,P(101));u.mem_write(LIST+0x10c,P(CHILD))
def hook(m,a,size,_):
    r=[m.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
    if a==0x4511b40c:assert r[0]==GUI;ret=DISP
    elif a==0x450d90f4:assert r[0]==DISP;ret=LIST
    elif a==0x452721e0:assert r[0]==CHILD;ret=15
    elif a==0x45286c14:freed.append(r[0]);ret=0
    elif a in (0x4528d270,0x4528ae14):assert r[0]==DISP;ret=0
    elif a==0x454bac50:
        assert r[0]==DISP
        assert bytes(m.mem_read(r[1],1))==b'\x07'
        draws.append(struct.unpack('<I',m.mem_read(r[1]+4,4))[0]);ret=0
    else:return
    for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(reg,0xdeadbeef)
    m.reg_write(UC_ARM_REG_R0,ret);m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
u.hook_add(UC_HOOK_CODE,hook)
def call(a,*args):
    u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
    for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(reg,v)
    u.emu_start(a|1,STOP,count=10000)
    assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
    return u.reg_read(UC_ARM_REG_R0)
# Regression: the library's alleged NoItemText truncates TEXTID to a byte.
call(0x450f8220,GUI,0x12345678)
assert bytes(u.mem_read(CHILD+93,1))==b'\x78' and not freed and not draws
# Correct title setter stores full TEXTID, frees old one and queues redraw.
call(0x4511b748,GUI,0x12345678)
assert struct.unpack('<I',u.mem_read(DISP+100,4))[0]==0x12345678
assert freed==[101] and draws==[0x12345678]
call(0x4511b748,GUI,0x12345679)
assert freed==[101,0x12345678] and draws==[0x12345678,0x12345679]
# Firmware application translator proves acquisition is subtype16 only.
for subtype,result in ((16,0x37b3),(15,0x37b2),(3,0)):
    u.mem_write(EVENT,struct.pack('<HH',0x37ac,subtype))
    assert call(0x453d24a0,EVENT)==result
for subtype,result in ((3,0x37b0),(4,0x37af),(5,0x37b1),(16,0)):
    u.mem_write(EVENT,struct.pack('<HH',0x37ab,subtype))
    assert call(0x453d24a0,EVENT)==result
report={'main_sha256':sha(raw),'cases':[
    {'name':name,'passed':True} for name in ('old_setter_is_byte_option','title_owns_text_and_redraws','stock_acquisition_event_translation','stock_record_stop_event_translation')],
    'real_main_setters_and_translator_executed':True,'display_backend_mocked':True,
    'physical_display_and_event_delivery_verified':False}
(ROOT/'reports/conversation-ui-emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('Exact MAIN UI/event regression: 4 cases passed; display backend mocked.')
