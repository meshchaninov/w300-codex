"""Execute the acquired PCM register application routine against fake MMIO only."""
import json
import struct
from analyze_bt_pcm_commands import ROM, VALID, ROOT
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

FAKE_MMIO = 0x60000
assert all(VALID[0xe3bc:0xe5b8])

def execute(parameter, slot, channel, *, field8=0x35, field4=6, initial=0xa55a):
    if not (0 <= parameter < 8 and 0 <= slot < 4 and 0 <= channel < 3
            and 0 <= field8 < 256 and 0 <= field4 < 16 and 0 <= initial <= 0xffff):
        raise ValueError('PCM emulator input outside packed field range')
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for address, size in ((0,0x48000),(0x1000000,0x10000),(0x50000,4096),(FAKE_MMIO,4096)):
        u.mem_map(address,size)
    u.mem_write(0,ROM)
    u.mem_write(0x1001070,struct.pack('<I',FAKE_MMIO))
    u.mem_write(0x1000a34,struct.pack('<I',0x1009000))
    # Active-count1 isolates field application; first-channel clock enable is separate.
    u.mem_write(0x100516c+5,b'\x01')
    u.mem_write(0x100516c+7,b'\x01')
    u.mem_write(0x100516c+8,bytes([(parameter^1)&7]))
    u.mem_write(0x100519c+channel*40+6,struct.pack('<H',slot|(field8<<2)|(field4<<10)))
    u.mem_write(FAKE_MMIO,struct.pack('<16H',*([initial]*16)))
    u.reg_write(UC_ARM_REG_R0,channel)
    u.reg_write(UC_ARM_REG_SP,0x1009800);u.reg_write(UC_ARM_REG_LR,0x50001)
    writes=[]
    def code(u,a,size,data):
        if a==0x50000:u.emu_stop();return
        assert 0xe3bc<=a<0xe59a and all(VALID[a:a+size]),hex(a)
    def write(u,access,address,size,value,data):
        if FAKE_MMIO<=address<FAKE_MMIO+4096:
            assert size==2 and address-FAKE_MMIO in (0,2,4,10,14),hex(address)
            writes.append([address-FAKE_MMIO,size,value])
    u.hook_add(UC_HOOK_CODE,code);u.hook_add(UC_HOOK_MEM_WRITE,write)
    u.emu_start(0xe3bd,0x50000,count=2000)
    assert u.reg_read(UC_ARM_REG_PC)==0x50000
    regs=list(struct.unpack('<16H',u.mem_read(FAKE_MMIO,32)))
    return {'parameter':parameter,'slot':slot,'channel':channel,
            'field8':field8,'field4':field4,'initial':initial,
            'registers':regs,'writes':writes}

def main():
    cases=[]
    for channel in range(3):
        for slot in range(4):
            for parameter in range(8):
                r=execute(parameter,slot,channel);regs=r['registers']
                assert regs[0]&7==parameter&6
                assert regs[1]&0xf0==((parameter^1)&1)*0xf0
                assert regs[0]&(1<<9)
                cases.append(r)
    out={'passed':True,'cases':len(cases),'hardware_execution':False,'function':'0xe3bd',
         'PCM_base_pointer':'0x01001070','FC07_cache':'0x01005174',
         'mapping':{'parameter_bit0':'inverted, copied to PCM+2 bits4..7',
                    'parameter_bits1_2':'copied to PCM+0 bits1..2','PCM_plus0_bit0':'cleared',
                    'PCM_plus0_bit9':'set at end'},
         'limits':['fake MMIO only','active channel count1 bypasses first-channel board-clock functions',
                   'electrical meanings of mapped register bits not established','no pin ownership or duplex audio proved'],
         'samples':cases[:8]}
    (ROOT/'research/w300-controller-pcm-registers.json').write_text(json.dumps(out,indent=2)+'\n')
    print('PCM register application cases passed:',len(cases))

if __name__=='__main__':main()
