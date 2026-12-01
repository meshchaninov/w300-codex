"""Execute stock incoming-SCO producer and address conversion, offline only."""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1]
def main():
    raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    rows=[]
    for linktype in (0,2):
        u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);n=(len(raw)+4095)&~4095
        u.mem_map(0x44140000,n);u.mem_write(0x44140000,raw);u.mem_protect(0x44140000,n,UC_PROT_READ|UC_PROT_EXEC)
        u.mem_map(0x100000,0x20000);u.mem_map(0x4c022000,4096)
        signal=0x100000;record=0x101000;wire=b'abcdef';native=wire[::-1];seen=[]
        u.mem_write(signal+12,wire);u.mem_write(signal+21,bytes([linktype]))
        def hook(u,a,size,_):
            if 0x4493ce58<=a<0x4493cf78 or 0x449398b4<=a<0x449398e6:return
            r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)];ret=0
            if a==0x44939c74:assert bytes(u.mem_read(r[0],6))==native;ret=record
            elif a==0x4493a528:ret=0
            elif a==0x44a0ed24:
                assert struct.pack('<II',r[0],r[1])[:6]==native and r[2]==linktype
                seen.append({'event':'3e91/A5','native_peer_is_reversed_HCI_order':True,'link_type':linktype})
            else:raise AssertionError(hex(a))
            u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        u.hook_add(UC_HOOK_CODE,hook);u.reg_write(UC_ARM_REG_R0,signal);u.reg_write(UC_ARM_REG_SP,0x10e000);u.reg_write(UC_ARM_REG_LR,0x110001)
        u.emu_start(0x4493ce59,0x110000,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==0x110000 and u.reg_read(UC_ARM_REG_SP)==0x10e000
        assert bytes(u.mem_read(record+38,3))==bytes([1,0,linktype]) and len(seen)==1
        rows.append({'pending_record_busy':1,'link_type':linktype,'emitted':seen})
    (ROOT/'research/w300-sco-incoming-layout.json').write_text(json.dumps({'hardware_executed':False,'cases':rows,'conclusion':'Compare pending+12 reversed against native peer; busy1 is expected for an incoming request awaiting acceptance.'},indent=2)+'\n')
    print('2 original incoming-SCO layout cases passed')
if __name__=='__main__':main()
