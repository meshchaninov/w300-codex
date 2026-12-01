"""Map stock codec configuration getters against a mocked register boundary.

No phone or hardware accesses. Names are from the firmware's parameter table;
successful cached getters do not establish actual analog hardware state.
"""
import hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT,BASE,TABLE,SHA


def main():
    raw=(ROOT/'build/main.raw').read_bytes();assert hashlib.sha256(raw).hexdigest()==SHA
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);size=(len(raw)+4095)&~4095
    u.mem_map(BASE,size);u.mem_write(BASE,raw);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x11000)
    u.mem_map(0x4c048000,4096)
    calls=[];sample=0
    def hook(u,address,size,data):
        if address==0x44a916b0:
            r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
            calls.append(dict(register=r[0],mask=r[1]))
            u.mem_write(r[2],bytes([sample&r[1]&255]))
            u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        elif not (0x448ff6a4<=address<0x448ff6ee or 0x448ffd6c<=address<0x449002dc):
            raise AssertionError('Unmodeled getter dependency '+hex(address))
    u.hook_add(UC_HOOK_CODE,hook)
    rows=[]
    for index in range(27,80):
        entry=struct.unpack_from('<7I',raw,TABLE+28*index-BASE)
        name=raw[entry[1]-BASE:].split(b'\0',1)[0].decode('ascii')
        observations=[];error=None
        for sample in (0,255,85,170):
            calls.clear();u.mem_write(0x100000,b'\xcc'*4)
            u.mem_write(0x4c0487b3,bytes([sample]))
            u.reg_write(UC_ARM_REG_R0,index);u.reg_write(UC_ARM_REG_R1,0x100000)
            u.reg_write(UC_ARM_REG_SP,0x10e000);u.reg_write(UC_ARM_REG_LR,0x110001)
            try:
                u.emu_start(0x448ffd6d,0x110000,count=1000)
                assert u.reg_read(UC_ARM_REG_PC)==0x110000 and u.reg_read(UC_ARM_REG_SP)==0x10e000
                observations.append(dict(register_fixture=sample,return_value=u.reg_read(UC_ARM_REG_R0),
                    output_u8=bytes(u.mem_read(0x100000,1))[0],calls=calls.copy()))
            except Exception as exc:
                error=str(exc);break
        row=dict(index=index,name=name,observations=observations)
        if error:row['unsupported']=error
        elif index==79:
            assert all(o['return_value']==1 and not o['calls'] and o['output_u8']==o['register_fixture'] for o in observations)
            row.update(software_state_byte='0x4c0487b3',physical_register_read=False)
        elif all(o['return_value']==1 and len(o['calls'])==1 for o in observations):
            mappings=[o['calls'][0] for o in observations]
            if mappings.count(mappings[0])==4:
                register=mappings[0]['register'];mask=mappings[0]['mask']
                shift=(mask&-mask).bit_length()-1 if mask else 0
                if mask and all(o['output_u8']==(o['register_fixture']&mask)>>shift for o in observations):
                    row.update(api_register=register,mask=mask,shift=shift,
                        cache_value_offset=3*((register+0x78)&255)+1)
        rows.append(row)
    out=dict(MAIN_sha256=SHA,hardware_executed=False,getter='0x448ffd6d',
        mocked_register_read='0x44a916b1',fields=rows,
        simple_mask_fields=sum('api_register' in r for r in rows),
        limitation='Firmware getter behavior and RAM-cache interpretation only; not physical codec register readback.')
    (ROOT/'research/w300-codec-fields.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Mapped',out['simple_mask_fields'],'of',len(rows),'fields')
    for row in rows:
        print(row['index'],row['name'],hex(row.get('api_register',0)),hex(row.get('mask',0)),row.get('unsupported',''))


if __name__=='__main__':main()
