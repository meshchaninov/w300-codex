"""Execute native probe, exact MAIN argument parser and registry binary search.

USB driver, command-name extraction and decimal conversion are mocked.
The actual dispatch, numeric tokenizer and output wrapper execute from MAIN.
This is not hardware proof.
No phone access. Output is tied to the exact code and MAIN hashes.
"""
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_ALL, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import *
from build_at_channel import ROOT, OUT, BASE, TABLE, REGISTRY, COUNT, MAIN_BASE, sha

main=(ROOT/'build/main.raw').read_bytes()
code=(OUT/'AtChannel.bin').read_bytes()
plan=json.loads((OUT/'plan.json').read_text())
assert sha(code)==plan['code_sha256']
patched=bytearray(main)
patched.extend(b"\xff"*max(0,BASE+len(code)-MAIN_BASE-len(patched)))
patched[BASE-MAIN_BASE:BASE-MAIN_BASE+len(code)]=code
patched[TABLE-MAIN_BASE:TABLE-MAIN_BASE+12]=bytes.fromhex(plan['table_new'])
STOP=0x110000
SP=0x10f000
CTX=0x100000
INNER=0x100100
ERR=0x100200
ARGS=0x101000
SCRATCH=0x102000
DESC=0x103000
CTYPE=0x104000

def pack(n):return struct.pack('<I',n)
def textz(u,p):
    result=bytearray()
    for i in range(4096):
        c=bytes(u.mem_read(p+i,1))
        if c==b'\0':return result.decode('ascii')
        result.extend(c)
    raise AssertionError('Unbounded string')

def machine():
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    size=(len(patched)+4095)&~4095
    u.mem_map(MAIN_BASE,size,UC_PROT_ALL);u.mem_write(MAIN_BASE,bytes(patched))
    u.mem_protect(MAIN_BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x11000)
    u.mem_map(0x4c046000,4096)
    # Only the digit classification used by the real decimal tokenizer.
    u.mem_write(0x4c0462f4,pack(CTYPE))
    for c in range(48,58):u.mem_write(CTYPE+c*2,struct.pack('<H',32))
    u.mem_write(CTX,pack(INNER)+pack(DESC)+bytes(8))
    u.mem_write(DESC,pack(REGISTRY)+pack(COUNT))
    return u

def run(u,entry,args,count=20000):
    saved=[UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
        UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11]
    for i,r in enumerate(saved):u.reg_write(r,0xcaf000+i)
    u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
    for r,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(r,v)
    u.emu_start(entry|1,STOP,count=count)
    assert u.reg_read(UC_ARM_REG_PC)==STOP
    assert u.reg_read(UC_ARM_REG_SP)==SP
    assert all(u.reg_read(r)==0xcaf000+i for i,r in enumerate(saved))
    return u.reg_read(UC_ARM_REG_R0)

u=machine()
for i in range(COUNT):
    entry=REGISTRY+i*12;p=struct.unpack('<I',u.mem_read(entry,4))[0]
    assert MAIN_BASE <= p < MAIN_BASE+len(patched), (i,hex(entry),hex(p))
    u.mem_write(ARGS,textz(u,p).encode()+b'\0')
    assert run(u,0x449261f5,[CTX,ARGS])==entry
    assert struct.unpack('<H',u.mem_read(CTX+10,2))[0]==i

pattern=lambda seed:bytes((seed+i*73+(i>>2))&255 for i in range(64)).hex()
cases=[
    ('0','+ECODEX:1,64,16'),
    ('1,42,0,1,255,256,32767,32768,65534,65535','+ECODEX:1,002a,0000000100ff01007fff8000fffeffff'),
    ('2,0','+ECODEX:2,0000,'+pattern(0)),
    ('2,65535','+ECODEX:2,ffff,'+pattern(65535)),
    ('',None),('3',None),('0,1',None),('2',None),('2,',None),
    ('2,65536',None),('2,-1',None),('2,hello',None),('2,1,2',None),
    ('1,42,0,1,2,3,4,5,6',None),('1,42,0,1,2,3,4,5,6,65536',None),
]
results=[]
for arguments,expected in cases:
    u=machine();inner=bytearray(32)
    struct.pack_into('<I',inner,4,ARGS);struct.pack_into('<I',inner,16,SCRATCH);inner[20]=4;inner[24]=5
    u.mem_write(INNER,bytes(inner));u.mem_write(ARGS,arguments.encode()+b'\0')
    u.mem_write(0x105000,b'*ECODEX=\0')
    output=[];calls=[]
    def hook(m,address,size,_):
        if address not in (0x44b9e440,0x44925bf0,0x44912454,0x4492cd2c,0x44912664,0x4492cd3c,0x44912698):return
        r=[m.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        if address==0x44b9e440:
            s=textz(m,r[0]);assert s.isdecimal() and r[1:3]==[0,10]
            result=min(int(s),0xffffffff)
        elif address==0x44925bf0:
            assert r[0]==INNER and r[2]==1
            m.mem_write(r[1],pack(0x105000));result=0
        elif address==0x44912454:
            assert r[0]==5;result=2
        elif address==0x44912664:
            assert r[0]==5 and r[2]<=148
            output.append(bytes(m.mem_read(r[1],r[2])).decode())
            result=1
        else:result=0
        calls.append(address)
        for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(reg,0xdeadbeef)
        m.reg_write(UC_ARM_REG_R0,result);m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    assert run(u,0x44925851,[CTX,ERR,ERR+4])==(1 if expected is None else 2)
    assert output==([] if expected is None else [expected]),(arguments,output,expected)
    assert bytes(u.mem_read(ERR,1))==b'\0'
    assert bytes(u.mem_read(ERR+4,1))==(b'\x04' if expected is None else b'\0')
    results.append({'arguments':arguments,'passed':True})

report={'code_sha256':sha(code),'raw_main_sha256':sha(main),'cases':results,
    'registry_lookups_executed':COUNT,'real_firmware_numeric_tokenizer_executed':True,
    'real_firmware_dispatcher_executed':True,'real_firmware_output_wrapper_executed':True,
    'real_firmware_end_check_executed':True,'mocked':['USB driver','command-name extraction','decimal string conversion'],
    'hardware_verified':False,'passed':True}
(OUT/'emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
print('Native cases:',len(results))
