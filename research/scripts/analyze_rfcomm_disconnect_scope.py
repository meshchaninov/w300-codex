"""Execute original W300 RFCOMM disconnect code with two synthetic links.

Offline only. Tests the stock per-connection lookup and emitted disconnect
message; cannot prove controller behavior, deregistration, or Mac PipeMgr safety.
"""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT=Path(__file__).resolve().parents[1]
BASE=0x44140000
SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
P=lambda n:struct.pack('<I',n)

def run(raw, state, dte, missing=False):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    u.mem_map(BASE,(len(raw)+4095)&~4095);u.mem_write(BASE,raw)
    u.mem_map(0x100000,0x10000);u.mem_map(0x4c022000,0x1000)
    table=0x101000;target=0x102000;other=0x102100;packet=0x103000
    u.mem_write(0x4c022ef0,P(table))
    u.mem_write(table,P(other)+P(target)+bytes(28))
    def entry(handle,ident,phase,index):
        b=bytearray(64);struct.pack_into('<I',b,0,ident)
        struct.pack_into('<I',b,12,0x220000|handle)
        struct.pack_into('<H',b,16,handle)
        b[20]=phase;b[21]=index&255
        return bytes(b)
    other_bytes=entry(0x121,0x77777777,3,6)
    u.mem_write(other,other_bytes)
    u.mem_write(target,entry(0x123,0x55555555,state,dte))
    actions=[]
    def ret(value=0):
        u.reg_write(UC_ARM_REG_R0,value);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def hook(u,addr,size,_):
        a,b,c=[u.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
        if addr==0x4493bdd0:
            assert a==0x55555555;ret(0xabc)
        elif addr==0x449392b8:
            assert a==0 and b==0xabc
            actions.append({'boundary':'connection_policy','handle':b});ret()
        elif addr==0x449a1f4c:
            assert a==0x4c022ef4 and b==dte
            actions.append({'boundary':'DTE_close','slot':b});ret()
        elif addr==0x44a4ece0:
            assert a==16 and b==0x22008002
            u.mem_write(packet,P(b)+bytes(12));ret(packet)
        elif addr==0x44a601d4:
            assert b==13
            ptr=struct.unpack('<I',u.mem_read(a,4))[0]
            payload=bytes(u.mem_read(ptr,16))
            assert struct.unpack_from('<H',payload,12)[0]==0x123
            actions.append({'boundary':'stack_message','message':payload.hex(),'destination':b});ret()
        elif (0x44951fec<=addr<0x44952048 or 0x44951068<=addr<0x44951088 or
              0x44a5dba0<=addr<0x44a5dbc0):pass
        else:raise AssertionError('Unexpected firmware instruction '+hex(addr))
    u.hook_add(UC_HOOK_CODE,hook)
    u.reg_write(UC_ARM_REG_SP,0x10e000);u.reg_write(UC_ARM_REG_LR,0x10f001)
    u.reg_write(UC_ARM_REG_R0,0x220124 if missing else 0x220123)
    u.emu_start(0x44951fed,0x10f000,count=2000)
    assert u.reg_read(UC_ARM_REG_PC)==0x10f000
    result=u.reg_read(UC_ARM_REG_R0)
    assert result==(3 if missing else 0)
    assert bytes(u.mem_read(other,64))==other_bytes
    if missing:assert actions==[]
    else:assert sum(a['boundary']=='stack_message' for a in actions)==1
    return dict(state=state,DTE_slot=dte,missing=missing,result=result,
                unrelated_entry_unchanged=True,actions=actions)

def main():
    raw=(ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==SHA
    cases=[run(raw,state,dte) for state in (0,2,3,4,5) for dte in (-1,3)]
    cases.append(run(raw,3,3,True))
    report=dict(MAIN_sha256=SHA,hardware_access=False,cases=cases,
        conclusion='Lookup and stack disconnect message target only the supplied synthetic RFCOMM handle.',
        limits=['Connection-policy and DTE functions intercepted, not executed.',
                'No controller, service-deregistration, Mac cleanup or hardware proof.'])
    path=ROOT/'research/w300-rfcomm-disconnect-scope.json'
    path.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=len(cases),report=str(path),hardware_access=False)))
if __name__=='__main__':main()
