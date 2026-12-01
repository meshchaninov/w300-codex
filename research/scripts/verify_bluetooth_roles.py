"""Execute the stock service dispatcher to distinguish names from implemented roles.

For unsupported roles the entire real function runs and returns. For supported
roles execution stops BEFORE the factory calls, without mocking their results.
No phone access and no claim that an audio path has been verified.
"""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R4,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC

ROOT=Path(__file__).resolve().parents[1]
BASE=0x44140000
RAW=(ROOT/'build/main.raw').read_bytes()

def inspect(role):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);size=(len(RAW)+4095)&~4095
    u.mem_map(BASE,size);u.mem_write(BASE,RAW);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
    u.mem_map(0x100000,0x11000)
    stop=0x110000;stack=0x108000
    u.reg_write(UC_ARM_REG_SP,stack);u.reg_write(UC_ARM_REG_LR,stop|1)
    for reg,v in ((UC_ARM_REG_R0,role),(UC_ARM_REG_R1,0),(UC_ARM_REG_R2,0),(UC_ARM_REG_R3,0)):u.reg_write(reg,v)
    selected=[];instructions=[]
    def hook(machine,address,size,_):
        instructions.append(address)
        if address==0x4494f638:
            table=machine.reg_read(UC_ARM_REG_R4)
            entry=struct.unpack('<III',machine.mem_read(table,12))
            assert entry[0]==role
            selected.append(dict(table=hex(table),factory=hex(entry[1]),other=hex(entry[2])))
            machine.emu_stop()
    u.hook_add(UC_HOOK_CODE,hook)
    u.emu_start(0x4494f609,stop,count=2000)
    result=dict(service=role,instructions=len(instructions),native_factory_called=False)
    if selected:result.update(status='factory_present_not_called',entry=selected[0])
    else:
        assert u.reg_read(UC_ARM_REG_PC)==stop and u.reg_read(UC_ARM_REG_SP)==stack
        assert all(0x4494f608<=a<0x4494f648 for a in instructions)
        result.update(status='stock_dispatcher_returned',return_value=u.reg_read(UC_ARM_REG_R0))
    return result

def main():
    results=[]
    for role,name in ((2,'Headset'),(4,'HandsFree'),(3,'HeadsetAG'),(5,'HandsFreeAG'),(17,'SerialPort')):
        r=inspect(role);r['name']=name
        if role in (2,4):assert r['status']=='stock_dispatcher_returned' and r['return_value']==0x53
        else:assert r['status']=='factory_present_not_called'
        results.append(r)
    report=dict(passed=True,raw_sha256=hashlib.sha256(RAW).hexdigest(),
        exact_function='0x4494f608',factory_table='0x443d2f34',results=results,
        implications=[
            'The built-in service registration path has no factory entries for HF or HS roles.',
            'Merely requesting service 4 or 2 cannot activate a stock headset implementation.',
            'This does not rule out a custom service implementation or firmware patch.',
            'Role dispatch evidence is not microphone/earpiece routing evidence.',
        ])
    (ROOT/'reports/bluetooth-native-role-dispatch.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
