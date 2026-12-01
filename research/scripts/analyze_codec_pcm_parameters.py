"""Verify PCM parameter metadata against original ROM getters, offline only.

These are audio configuration parameters. Names alone do not prove hardware
register bit meanings, bus direction, clock ownership or an SCO audio route.
"""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
BASE, TABLE = 0x44140000, 0x443bf504
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'


def main():
    raw = (ROOT / 'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw) + 4095) & ~4095
    u.mem_map(BASE, size)
    u.mem_write(BASE, raw)
    u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_map(0x100000, 0x11000)
    def guard(u, address, size, data):
        assert 0x448fabf0 <= address < 0x448fad04, hex(address)
    u.hook_add(UC_HOOK_CODE, guard)
    checks = 0
    def call(entry, index, value=None):
        nonlocal checks
        u.reg_write(UC_ARM_REG_R0, index & 0xffffffff)
        if value is not None:
            u.mem_write(0x100000, struct.pack('<h', value))
            u.reg_write(UC_ARM_REG_R1, 0x100000)
        u.reg_write(UC_ARM_REG_SP, 0x10e000)
        u.reg_write(UC_ARM_REG_LR, 0x110001)
        u.emu_start(entry | 1, 0x110000, count=200)
        assert u.reg_read(UC_ARM_REG_PC) == 0x110000
        assert u.reg_read(UC_ARM_REG_SP) == 0x10e000
        checks += 1
        return u.reg_read(UC_ARM_REG_R0)
    rows = []
    for index in range(84):
        address = TABLE + 28 * index
        data = raw[address - BASE:address - BASE + 28]
        identity, name_ptr, counts, bounds, enabled, validator, scope = struct.unpack('<7I', data)
        name = raw[name_ptr - BASE:].split(b'\0', 1)[0].decode('ascii')
        assert call(0x448facc4, index) == (identity >> 16)
        if 'PCM' not in name:
            continue
        assert call(0x448fac60, index) == (counts & 0xffff)
        assert call(0x448face8, index) == (counts >> 16)
        assert validator == 0x448fabf1
        lo, hi = bounds & 0xffff, bounds >> 16
        # Firmware validates signed16 inputs against unsigned metadata bounds.
        for value in (-1, 0, 1, 2, 255, 256, 32767):
            assert call(validator, index, value) == (0 if lo <= value <= hi else 3)
        rows.append(dict(index=index, name=name, configuration_blob_offset=hex(identity >> 16),
                         table_entry=hex(address), value_count=counts & 0xffff,
                         metadata_upper_count=counts >> 16, minimum=lo, maximum=hi,
                         enabled=enabled, scope_raw=scope))
    for index in (-1, 84):
        assert call(0x448facc4, index) == 0xffffffff
        assert call(0x448fac60, index) == 0
    report = dict(MAIN_sha256=SHA, hardware_executed=False, table=hex(TABLE),
                  original_ARM_checks=checks, parameters=rows,
                  limitation='Metadata and validation verified only. Offset is a byte offset used by configuration extraction at 0x448fab55, not a hardware register ID. Physical PCM route remains unverified.')
    (ROOT / 'research/w300-codec-pcm-parameters.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{checks} original-ROM checks passed; {len(rows)} PCM parameters identified; no hardware access')


if __name__ == '__main__':
    main()
