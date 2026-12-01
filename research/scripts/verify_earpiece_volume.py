"""Execute R4EA031 gain selection offline; does not emulate keys or hardware.

The environment mocks an idle phone without accessories, mute, or a call.
Run with the same Unicorn 2.1.4 environment as verify_earpiece.py.
"""
import hashlib
import json
from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
main = (ROOT / 'build/main.raw').read_bytes()
original = ROOT / 'firmware/original/W300_R4EA031_MAIN_GENERIC_JE_RED49.mbn'
assert hashlib.sha256(original.read_bytes()).hexdigest() == 'a0a99ed8ef6e9dbdfa709a5d3458330152ece1dfb673d704fd218a41bac1e4f7'
# Reject a substituted raw image even if the named original remains intact.
from verify_main import blocks
assert main == b''.join(data for _, data, _ in blocks(original.read_bytes()))
base = 0x44140000
assert main[0x448ce608-base:0x448ce60a-base] == bytes([3, 34])
cases = []
for call_level in (9, 17):
    for media_level in range(18, 34):
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        u.mem_map(base, (len(main) + 4095) & ~4095)
        u.mem_write(base, main)
        u.mem_map(0x4c0de000, 4096)
        u.mem_write(0x4c0dee3c, bytes([call_level, 4, media_level]) + bytes(8))
        u.mem_map(0x100000, 0x2000)
        sp, out, stop = 0x100f00, 0x100080, 0x101000
        u.mem_write(sp, struct.pack('<4I', 100, 100, 0, 0))
        for reg, val in ((UC_ARM_REG_R0, 27), (UC_ARM_REG_R1, 0),
                         (UC_ARM_REG_R2, 0), (UC_ARM_REG_R3, out),
                         (UC_ARM_REG_SP, sp), (UC_ARM_REG_LR, stop | 1)):
            u.reg_write(reg, val)
        # Only environment predicates are mocked; gain lookup, settings read,
        # scaling, and the original firmware's integer division execute as-is.
        environment = {0x453e4e28, 0x453e108c, 0x453e4f30,
                       0x453e4f18, 0x453def20}
        def hook(m, address, size, _):
            if address in environment:
                m.reg_write(UC_ARM_REG_R0, 0)
                m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR))
        u.hook_add(UC_HOOK_CODE, hook)
        u.emu_start(0x453e5f69, stop, count=3000)
        assert u.reg_read(UC_ARM_REG_PC) == stop
        assert u.reg_read(UC_ARM_REG_SP) == sp
        gain = u.reg_read(UC_ARM_REG_R0)
        if gain >= 2**31: gain -= 2**32
        expected = struct.unpack_from('b', main, 0x448ce5b0-base+media_level)[0]
        assert gain == expected
        assert bytes(u.mem_read(out, 1)) == b'\x03'
        cases.append(dict(call_level=call_level, media_level=media_level, gain_db=gain))
report = dict(firmware='W300 R4EA031 GENERIC_JE',
              audio_type=27, volume_class=3, cases=cases,
              environment='mocked idle phone, no call/accessory/mute, 100% scaling',
              original_gain_code_executed=True,
              sidekey_reset_reproduced=False, hardware_test=False,
              conclusion='In this environment earpiece test follows media level; call level has no effect.')
(ROOT / 'reports/earpiece-volume-emulation.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed_cases': len(cases), 'conclusion': report['conclusion']}))
