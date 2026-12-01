"""Execute stock SCO dispatch below request marshalling, with no hardware IO.

Original peer lookup and packet selection run. Controller calls are captured;
no data is sent. Synthetic peer/handles distinguish ACL from existing SCO.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1];BASE=0x44140000
SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
PEER=bytes.fromhex('112233445566');RECORD=0x4c04b408;CONFIG=0x100000;STATUS=0x100100
STACK=0x10e000;STOP=0x110000;TAG=0x43441234;PID=0x1234
P=lambda x:struct.pack('<I',x)

def main():
    raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);size=(len(raw)+4095)&~4095
    u.mem_map(BASE,size);u.mem_write(BASE,raw);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x11000);u.mem_map(0x4c04b000,4096)
    calls=[];rows=[]
    def hook(u,a,size,data):
        r=[u.reg_read(x) for x in REGS]
        if a in (0x44a535cc,0x44a42c18,0x44a5376c,0x44a535ac):
            sp=u.reg_read(UC_ARM_REG_SP)
            calls.append(dict(entry=hex(a),registers=r,stack=list(struct.unpack('<6I',u.mem_read(sp,24)))))
            result=0
        elif a==0x4493a580:result=0 # unrelated peer bookkeeping
        elif (0x4493c8cc<=a<0x4493cac4 or 0x4493bfa0<=a<0x4493bfe0 or
              0x44939c74<=a<0x44939cc0 or 0x4493a0c8<=a<0x4493a0ee):return
        else:raise AssertionError('Unclassified native call '+hex(a))
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    def init(selector=0xffff,busy=0,peer=PEER,link_type=2):
        u.mem_write(0x4c04b000,bytes(4096))
        for i in range(7):u.mem_write(RECORD+i*52+26,struct.pack('<HH',0xffff,0xffff))
        u.mem_write(RECORD+20,PEER);u.mem_write(RECORD+26,struct.pack('<HH',0x123,0x456))
        u.mem_write(RECORD+38,bytes([busy,0,link_type]))
        b=bytearray(raw[0x443ceb94-BASE:0x443cebac-BASE]);b[:8]=struct.pack('<H',selector)+peer
        u.mem_write(CONFIG,bytes(b));u.mem_write(STATUS,b'\xcc');calls.clear()
    def invoke(entry,args,stack=()):
        for reg,value in zip(REGS,args):u.reg_write(reg,value)
        u.mem_write(STACK,b''.join(P(v) for v in stack)+bytes(64))
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(entry|1,STOP,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        return bytes(u.mem_read(STATUS,1))[0]
    for name,selector,busy,peer,kind,status,expected in (
        ('new_by_address',0xffff,0,PEER,2,0,0x123),
        ('existing_synchronous_link',0x456,0,PEER,2,0,0x456),
        ('ACL_is_not_a_selector',0x123,0,PEER,2,0x52,None),
        ('missing_peer',0xffff,0,b'abcdef',2,0x52,None),
        ('busy_peer',0xffff,1,PEER,2,0x55,None),
        ('existing_legacy_link',0x456,0,PEER,0,0,0x456)):
        init(selector,busy,peer,kind)
        actual=invoke(0x4493c92c,(CONFIG,STATUS,TAG,PID));assert actual==status,(name,actual)
        if expected is None:assert not calls
        else:
            assert len(calls)==1 and calls[0]['registers'][1]==expected
            assert bytes(u.mem_read(RECORD+44,8))==P(TAG)+P(PID)
        rows.append(dict(case=name,status=status,calls=list(calls)))
    # Accept finds a peer from config but actually uses the one stored in the
    # pending controller message. Demonstrate why a blind accept is unsafe.
    for name,pending_peer in (('accept_matching_pending',PEER),('accept_mismatched_pending',b'abcdef')):
        init();pending=0x100200;u.mem_write(pending,bytes(12)+pending_peer+bytes(8))
        u.mem_write(0x4c04b580,P(pending))
        assert invoke(0x4493ca0c,(CONFIG,1,0,TAG),(PID,STATUS))==0
        assert len(calls)==1 and calls[0]['entry']=='0x44a5376c'
        forwarded=struct.pack('<II',*calls[0]['registers'][2:4])[:6]
        assert forwarded==pending_peer
        assert bytes(u.mem_read(0x4c04b580,4))==P(0)
        rows.append(dict(case=name,status=0,forwarded_peer_hex=forwarded.hex(),calls=list(calls)))
    report=dict(MAIN_sha256=SHA,hardware_executed=False,original_ARM_calls=len(rows),cases=rows,
        connect_selector='FFFF resolves peer by address and uses peer record +26 ACL handle; a non-FFFF selector is looked up at +28 existing SCO handle',
        peer_record_base=hex(RECORD),peer_record_stride=52,
        accept_caveat='Original accept trusts global pending message 4c04b580, does not compare its peer to requested peer, and dereferences it without a null check. Do not issue speculative accept.',
        mocked=['controller calls','peer bookkeeping'],unverified=['actual SCO negotiation','PCM routing','sound'])
    (ROOT/'research/w300-sco-dispatch.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f'{len(rows)} stock SCO dispatch cases passed; no phone or controller IO')
if __name__=='__main__':main()
