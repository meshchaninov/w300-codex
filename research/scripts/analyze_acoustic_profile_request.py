"""Execute the stock APF request/response wrappers with mocked OSE transport.

No phone access, profile loading, codec writes or DSP writes. This establishes
message framing only; switching/restoring a live profile remains unverified.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT,BASE,SHA


def main():
    raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);size=(len(raw)+4095)&~4095
    u.mem_map(BASE,size);u.mem_write(BASE,raw);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x20000);u.mem_map(0x4c0ba000,4096)
    u.mem_write(0x4c0ba0bc,struct.pack('<I',123))
    alloc_fail=False;sent=[];allocs=[];assertions=[]
    def wide(ptr):
        data=bytearray()
        for i in range(257):
            pair=bytes(u.mem_read(ptr+2*i,2));data+=pair
            if pair==b'\0\0':return bytes(data)
        raise AssertionError('Unbounded string')
    def hook(u,a,size,data):
        r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        result=0
        if a==0x44dad0dc:result=len(wide(r[0]))//2-1
        elif a==0x44dad0a0:u.mem_write(r[0],wide(r[1]));result=r[0]
        elif a==0x44c9db54:
            allocs.append((r[0],r[1]));assert r[:2]==[528,0x3c5c]
            result=0 if alloc_fail else 0x108000
            if result:u.mem_write(result,struct.pack('<I',r[1])+bytes(524))
        elif a==0x44c4751c:u.mem_write(r[0]+4,struct.pack('<I',r[1]))
        elif a==0x44ca3be8:result=77
        elif a==0x44c9db5c:
            p=struct.unpack('<I',u.mem_read(r[0],4))[0]
            sent.append(dict(destination=r[1],payload=bytes(u.mem_read(p,528))))
            u.mem_write(r[0],bytes(4))
        elif a==0x44911470:assertions.append(r[1])
        elif 0x44c028fc<=a<0x44c029ee or 0x44c0271e<=a<0x44c02728:return
        else:raise AssertionError('Unmodeled native dependency '+hex(a))
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    def call(entry,*args):
        for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(reg,v)
        u.reg_write(UC_ARM_REG_SP,0x11e000);u.reg_write(UC_ARM_REG_LR,0x11f001)
        u.emu_start(entry|1,0x11f000,count=3000)
        assert u.reg_read(UC_ARM_REG_PC)==0x11f000 and u.reg_read(UC_ARM_REG_SP)==0x11e000
        return u.reg_read(UC_ARM_REG_R0)
    rows=[]
    ctrl,path=0x100000,0x101000
    for name in ('/ifs/settings/acoustic/handset_0_call.apf','/ifs/settings/acoustic/handset_1_call.apf','x'*255):
        for flag,aux in [(0,0),(1,7)]:
            sent.clear();allocs.clear();u.mem_write(ctrl,struct.pack('<II',1,0x12345678));u.mem_write(path,(name+'\0').encode('utf-16le'))
            assert call(0x44c028fc,ctrl,path,flag,aux)==1
            assert len(sent)==1 and sent[0]['destination']==123
            b=sent[0]['payload'];assert struct.unpack_from('<II',b)==(0x3c5c,0x12345678)
            assert b[10:10+2*(len(name)+1)]==(name+'\0').encode('utf-16le')
            assert b[522]==flag and struct.unpack_from('<H',b,524)[0]==aux
            rows.append(dict(path_chars=len(name),flag=flag,aux=aux,result=1))
    for nullctrl,nullpath,longpath in [(True,False,False),(False,True,False),(False,False,True)]:
        sent.clear();allocs.clear();u.mem_write(path,('x'*256+'\0').encode('utf-16le'))
        assert call(0x44c028fc,0 if nullctrl else ctrl,0 if nullpath else path,0,0)==6
        assert not sent and not allocs
    alloc_fail=True;sent.clear();u.mem_write(path,('test\0').encode('utf-16le'))
    assert call(0x44c028fc,ctrl,path,0,0)==3 and not sent
    for code in [0,1,3,6,255]:
        u.mem_write(path,struct.pack('<II',0x3c93,0x12345678)+bytes([code]))
        assert call(0x44c029cc,path)==code
    u.mem_write(path,struct.pack('<II',0x3c90,0)+b'\0')
    assert call(0x44c029cc,path)==8
    report=dict(MAIN_sha256=SHA,hardware_executed=False,original_wrapper_checks=16,
      request_entry='0x44c028fd',response_entry='0x44c029cd',request_id='0x3c5c',response_id='0x3c93',
      request_bytes=528,path_offset=10,path_max_characters=255,control='async byte at0; generation tag at4',
      destination_PID_global='0x4c0ba0bc',flag_offset=522,aux_u16_offset=524,reply_status_offset=8,
      source_load_function='0x448fbd5c',profile_loader='0x4490cac8',codec_commit='0x449002e8',
      profile_cache=dict(base='0x4c04bbb8',entry_stride=4590,entries=raw[0x4467b885-BASE],current_index='0x4c04a741'),
      cases=rows,limits=['Transport mocked; no actual profile file read or codec route enabled',
       'flag and auxiliary semantics not fully established; do not invent a profile lease',
       'Response parser does not validate sender/generation; host owner must do so',
       'A live switch requires preserving current profile and paired restoration after SCO closes'])
    (ROOT/'research/w300-acoustic-profile-request.json').write_text(json.dumps(report,indent=2)+'\n')
    print('16 original ARM request/response checks passed; no phone access')

if __name__=='__main__':main()
