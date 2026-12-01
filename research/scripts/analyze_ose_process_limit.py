"""Execute the original OSE record-allocation branch with synthetic RAM only.

Stop before allocating memory or entering the kernel error handler. This proves
which fields the firmware checks; it cannot establish the handset's live limit
or the cause of a prior reboot.
"""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x44140000
RAW = (ROOT / 'build/main.raw').read_bytes()
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
P = lambda n: struct.pack('<I', n)

def check(extent, maximum, reuse, expected):
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(BASE, (len(RAW) + 4095) & ~4095)
    u.mem_write(BASE, RAW)
    u.mem_map(0x4c0b5000, 0x2000)
    u.mem_map(0x4c100000, 4096)
    u.mem_write(0x4c0b60bc, struct.pack('<H', extent))
    u.mem_write(0x4c0b60c4, P(maximum))
    u.mem_write(0x4c0b6100, P(0x4c100000 if reuse else 0))
    u.mem_write(0x4c100008, P(0x4c100100))
    u.reg_write(UC_ARM_REG_R10, 0x4c0b54b0)
    for reg in (UC_ARM_REG_R7, UC_ARM_REG_R8):
        u.reg_write(reg, 0x13)
    u.reg_write(UC_ARM_REG_R9, 0)
    reached, writes = [], []
    endpoints = {0x44183284: 'allocate_new', 0x44183268: 'kernel_error',
                 0x441832c8: 'reuse_record'}
    def hook(u, address, size, data):
        if address in endpoints:
            reached.append(endpoints[address])
            u.emu_stop()
    u.hook_add(UC_HOOK_CODE, hook)
    u.hook_add(UC_HOOK_MEM_WRITE, lambda u, access, a, size, value, data:
               writes.append((a, size, value)))
    u.emu_start(0x44183224, 0x441832cc, count=50)
    assert reached == [expected], (extent, maximum, reuse, reached)
    assert all(a in (0x4c0b6100, 0x4c0b54c8) for a, _, _ in writes), writes
    if reuse:
        assert bytes(u.mem_read(0x4c0b6100, 4)) == P(0x4c100100)
    return dict(allocated_extent=extent, configured_maximum=maximum,
                reusable_record=bool(reuse), branch=expected)

def main():
    assert hashlib.sha256(RAW).hexdigest() == SHA
    cases = [check(*case) for case in (
        (299, 300, False, 'allocate_new'),
        (300, 300, False, 'kernel_error'),
        (300, 512, False, 'allocate_new'),
        (300, 300, True, 'reuse_record'),
        (299, 300, True, 'reuse_record'),
    )]
    report = dict(passed=True, cases=cases, firmware_sha256=SHA,
                  hardware_executed=False,
                  allocated_extent='u16 at0x4c0b60bc',
                  configured_maximum='u32 at0x4c0b60c4',
                  reusable_record_head='u32 at0x4c0b6100',
                  evidence={'allocate_branch': '0x44183224..0x441832c8',
                            'return_record': '0x4417c318..0x4417c348',
                            'configure_maximum': '0x44188e90..0x44188ea4'},
                  live_limit_known=False, reboot_cause_confirmed=False)
    path = ROOT / 'research/w300-ose-process-limit.json'
    path.write_text(json.dumps(report, indent=2) + '\n')
    print(len(cases), 'native allocation-branch cases passed;', path)

if __name__ == '__main__':
    main()
