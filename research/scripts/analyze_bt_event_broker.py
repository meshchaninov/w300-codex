"""Execute stock subscribe, delivery and unsubscribe; mock OSE/heap only.

This checks A5 delivery ownership before adding an incoming SCO receiver.
No radio, handset, PCM or flash access.
"""
import json, struct, hashlib
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1]
BASE=0x44140000; DATA=0x100000; STACK=0x10e000; STOP=0x110000
OWNER=0x1234; PUBLISHER=0x5678; TAG=0x434b0010
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
P=lambda x:struct.pack('<I',x)

def main():
    raw=(ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB); n=(len(raw)+4095)&~4095
    u.mem_map(BASE,n);u.mem_write(BASE,raw);u.mem_protect(BASE,n,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(DATA,0x11000);u.mem_map(0x4c0ab000,4096);u.mem_map(0x4c0ba000,4096)
    u.mem_write(0x4c0ab4e9,b'\x3f');u.mem_write(0x4c0ba014,P(0x9999))
    allocs={};sent=[];freed=[];next_ptr=DATA+0x2000;sender=OWNER
    def word(p):return struct.unpack('<I',u.mem_read(p,4))[0]
    def hook(u,a,size,_):
        nonlocal next_ptr
        r=[u.reg_read(x) for x in REGS];result=0
        if a in (0x44c9db54,0x44ca3bf0):
            result=next_ptr;next_ptr+=(r[0]+31)&~31;allocs[result]=r[0]
            u.mem_write(result,bytes(r[0]))
            if a==0x44c9db54:u.mem_write(result,P(r[1]))
        elif a==0x44c4751c:u.mem_write(r[0]+4,P(r[1]))
        elif a==0x44ca6270:result=sender
        elif a==0x44ca3be8:result=0x9999
        elif a==0x44ca3c00:freed.append(r[0])
        elif a in (0x44c9db5c,0x44c991a0):
            ptr=word(r[0]);sent.append(dict(destination=r[2] if a==0x44c991a0 else r[1],
                original_sender=r[1] if a==0x44c991a0 else None,hex=bytes(u.mem_read(ptr,allocs[ptr])).hex()))
            u.mem_write(r[0],P(0))
        elif 0x44d392e8<=a<0x44d39778 or 0x44d398a8<=a<0x44d398b8 or 0x44c101e0<=a<0x44c1025e:return
        else:raise AssertionError('Unclassified ARM call '+hex(a))
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    def call(a,*args):
        for reg,value in zip(REGS,(*args,0,0,0,0)):u.reg_write(reg,value)
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(a|1,STOP,count=100000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        return u.reg_read(UC_ARM_REG_R0)
    rows=[]
    u.mem_write(DATA,P(1)+P(TAG))
    assert call(0x44c101e0,DATA,0,0xa5)==1
    request=bytes.fromhex(sent[-1]['hex']);assert request[:8]==P(0x3dcb)+P(TAG)
    assert request[8]==0 and request[10:12]==b'\xa5\0'
    rows.append(dict(case='subscribe_wrapper',message=sent[-1]))
    u.mem_write(DATA+128,request);call(0x44d39338,DATA+128)
    assert bytes.fromhex(sent[-1]['hex'])==P(0x3dd1)+P(TAG)+bytes(4)
    table=word(0x4c0ab0cc+0xa5*4)
    assert bytes(u.mem_read(table,12))==P(OWNER)+P(TAG)+P(0)
    rows.append(dict(case='subscriber_added',message=sent[-1]))
    payload=P(0x3e91)+P(0)+b'abcdef'+b'\x02\0'
    u.mem_write(DATA+256,P(0x3ddc)+struct.pack('<HBBH',0xa5,0,0,len(payload))+payload)
    sender=PUBLISHER;call(0x44d39650,DATA+256)
    assert sent[-1]['destination']==OWNER and sent[-1]['original_sender']==PUBLISHER
    assert bytes.fromhex(sent[-1]['hex'])==P(0x3e91)+P(TAG)+payload[8:]
    rows.append(dict(case='delivery_preserves_publisher_and_sets_subscription_tag',message=sent[-1]))
    sender=OWNER
    assert call(0x44c101e0,DATA,1,0xa5)==1
    request=bytes.fromhex(sent[-1]['hex']);assert request[8]==1
    u.mem_write(DATA+128,request);call(0x44d39338,DATA+128)
    assert bytes.fromhex(sent[-1]['hex'])[8]==0
    table=word(0x4c0ab0cc+0xa5*4);assert table==0 or word(table)==0
    before=len(sent);sender=PUBLISHER;call(0x44d39650,DATA+256);assert len(sent)==before
    rows.append(dict(case='unsubscribe_removes_only_caller_and_stops_delivery'))
    out=dict(hardware_executed=False,cases=rows,subscription_wrapper='44c101e1',
        request='3dcb',reply='3dd1',event='A5/3e91',event_sender='original Bluetooth publisher, not broker',
        event_tag='subscription request tag',incoming_accept_tested=False)
    (ROOT/'research/w300-event-broker.json').write_text(json.dumps(out,indent=2)+'\n')
    print(f'{len(rows)} stock broker checks passed; no handset IO')
if __name__=='__main__':main()
