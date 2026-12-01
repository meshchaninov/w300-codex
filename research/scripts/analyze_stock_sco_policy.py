"""Execute stock HandsFree incoming-SCO policy with synthetic COM objects.

Only peer lookup and COM boundaries are mocked. No phone/radio/flash access.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1]
P=lambda x:struct.pack('<I',x)
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
def main():
    raw=(ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    rows=[]
    for known,phase,reason in ((False,0,15),(False,4,15),(True,0,13)):
        u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);n=(len(raw)+4095)&~4095
        u.mem_map(0x44140000,n);u.mem_write(0x44140000,raw);u.mem_protect(0x44140000,n,UC_PROT_READ|UC_PROT_EXEC)
        u.mem_map(0x100000,0x20000)
        app=0x100000;common=0x100100;device=0x100300;vt=0x100400;record=0x100500;sp=0x10e000;stop=0x110000
        u.mem_write(app,P(0)+P(common));u.mem_write(common,P(app));u.mem_write(common+110,bytes([phase]))
        u.mem_write(device,P(vt));u.mem_write(vt+32,P(0x111001));u.mem_write(vt+80,P(0x111101))
        u.mem_write(record+36,P(42));seen=[]
        def word(a):return struct.unpack('<I',u.mem_read(a,4))[0]
        def hook(u,a,size,_):
            r=[u.reg_read(x) for x in REGS];ret=0
            if 0x45136190<=a<0x45136308:return
            if a==0x111000:
                assert r[0]==device;u.mem_write(r[1],b'abcdef')
            elif a==0x45137488:
                assert struct.pack('<II',r[1],r[2])[:6]==b'abcdef';ret=record if known else 0
            elif a==0x111100:
                stack=u.reg_read(UC_ARM_REG_SP)
                assert r[0]==device and r[1]==app+40 and r[2]==0
                assert r[3]==(42 if known else 0)
                assert word(stack)==reason;u.mem_write(word(stack+4),P(0))
                seen.append({'operation':'reject','reason':word(stack)})
            else:raise AssertionError('Unexpected call '+hex(a))
            u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        u.hook_add(UC_HOOK_CODE,hook)
        for reg,value in zip(REGS,(app,device,0,0)):u.reg_write(reg,value)
        u.reg_write(UC_ARM_REG_SP,sp);u.reg_write(UC_ARM_REG_LR,stop|1)
        u.emu_start(0x45136191,stop,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==stop and u.reg_read(UC_ARM_REG_SP)==sp
        assert seen==[{'operation':'reject','reason':reason}]
        rows.append({'known_peer':known,'application_phase':phase,'calls':seen})
    report={'hardware_executed':False,'entry':'0x45136191','unknown_peer_rejection_confirmed':True,'cases':rows,'caveat':'Proves stock policy in synthetic fixtures, not yet a live trace of the Mac SCO event.'}
    (ROOT/'research/w300-stock-sco-policy.json').write_text(json.dumps(report,indent=2)+'\n')
    print('3 stock SCO policy ARM cases passed')
if __name__=='__main__':main()
