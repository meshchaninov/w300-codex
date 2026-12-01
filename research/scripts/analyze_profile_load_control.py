"""Execute stock profile-load handler to establish its notification flag ABI.

The profile loader is intercepted: no claim about codec or DSP side effects.
This proves exactly what flag0/flag1 and aux do to the native owner slots.
"""
import hashlib
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from analyze_codec_pcm_parameters import ROOT, BASE, SHA


def main():
    raw = (ROOT / 'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw) + 4095) & ~4095
    u.mem_map(BASE, size); u.mem_write(BASE, raw); u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
    for addr, size in ((0x100000, 0x20000), (0x4c049000, 0x2000), (0x4c280000, 0x2000)):
        u.mem_map(addr, size)
    loader_result = 0
    loads = []
    def hook(u, address, size, data):
        value = 0
        if address == 0x44bfe668:
            pass
        elif address == 0x4490c95c:
            value = 0x4c04a738
        elif address == 0x4490cac8:
            assert bytes(u.mem_read(0x4c280eae, 1)) == b'\1'
            loads.append(u.reg_read(UC_ARM_REG_R0)); value = loader_result
        elif 0x448fbd5c <= address < 0x448fbdfc:
            return
        else:
            raise AssertionError('Unexpected native dependency ' + hex(address))
        u.reg_write(UC_ARM_REG_R0, value)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE, hook)
    rows = []
    for flag in (0, 1):
        for aux in (0, 7, 65535):
            for loader_result in (0, 1):
                loads.clear()
                u.mem_write(0x4c0495ca, bytes.fromhex('aa00') + struct.pack('<IHHI', 0x11112222, 0x3333, 0, 0x44445555))
                u.mem_write(0x4c0495d9, b'\xff')
                values = (0x101000, flag, aux, 0x55667788)
                for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), values):
                    u.reg_write(reg, value)
                u.mem_write(0x11e000, struct.pack('<I', 0x9876))
                u.reg_write(UC_ARM_REG_SP, 0x11e000); u.reg_write(UC_ARM_REG_LR, 0x11f001)
                u.emu_start(0x448fbd5d, 0x11f000, count=1000)
                assert u.reg_read(UC_ARM_REG_PC) == 0x11f000
                assert u.reg_read(UC_ARM_REG_SP) == 0x11e000
                assert loads == [0x101000]
                assert bytes(u.mem_read(0x4c280eae, 1)) == b'\0'
                assert bytes(u.mem_read(0x4c0495d9, 1)) == b'\0'
                enabled = bytes(u.mem_read(0x4c0495ca, 1))[0]
                owner, event, padding, tag = struct.unpack('<IHHI', u.mem_read(0x4c0495cc, 12))
                result = u.reg_read(UC_ARM_REG_R0)
                if loader_result:
                    assert result == 6 and (enabled, owner, event, tag) == (0xaa, 0x11112222, 0x3333, 0x44445555)
                elif flag:
                    assert result == 0 and (enabled, owner, event, tag) == (1, 0x9876, aux, 0x55667788)
                else:
                    assert result == 0 and (enabled, owner, event, tag) == (0, 0, 0, 0)
                rows.append(dict(flag=flag, aux=aux, loader_result=loader_result, result=result,
                                 notification_enabled=enabled, owner=owner, event=event, tag=tag))
    out = dict(MAIN_sha256=SHA, hardware_executed=False, original_handler_cases=len(rows),
               handler='0x448fbd5d', notification_flag='0x4c0495ca', owner_PID='0x4c0495cc',
               notification_event_u16='0x4c0495d0', notification_tag='0x4c0495d4', cases=rows,
               conclusions=['flag0 clears the native notification owner on successful load; aux is ignored.',
                            'flag1 registers request sender PID, aux event and request tag.',
                            'Load failure preserves previous notification owner slots.',
                            'Only use flag0 when all native notification slots are initially unowned; otherwise refuse.',
                            'Loader effects are mocked here; separate profile-cache and callback checks are required.'])
    path = ROOT / 'research/w300-profile-load-control.json'
    path.write_text(json.dumps(out, indent=2) + '\n')
    print(len(rows), 'original handler cases passed; flag/aux owner-slot effects verified offline')


if __name__ == '__main__':
    main()
