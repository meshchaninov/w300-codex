"""Read stock HCI vendor-command names by emulating the ROM formatter offline."""
import hashlib
import json
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x44140000
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'


def main():
    raw = (ROOT / 'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    u.mem_map(BASE, (len(raw) + 4095) & ~4095)
    u.mem_write(BASE, raw)
    u.mem_protect(BASE, (len(raw) + 4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_map(0x100000, 0x11000)
    def guard(u, address, size, data):
        assert 0x44a5c760 <= address < 0x44a5c8b0, hex(address)
    u.hook_add(UC_HOOK_CODE, guard)
    rows = []
    for ocf in range(1024):
        u.reg_write(UC_ARM_REG_R0, 0xfc00 | ocf)
        u.reg_write(UC_ARM_REG_SP, 0x10e000)
        u.reg_write(UC_ARM_REG_LR, 0x110001)
        u.emu_start(0x44a5c761, 0x110000, count=200)
        assert u.reg_read(UC_ARM_REG_PC) == 0x110000
        assert u.reg_read(UC_ARM_REG_SP) == 0x10e000
        ptr = u.reg_read(UC_ARM_REG_R0)
        assert BASE <= ptr < BASE + len(raw)
        name = raw[ptr - BASE:].split(b'\0', 1)[0].decode('ascii')
        if name != 'Unknown_VendorSpecificCmd':
            rows.append({'opcode': f'{0xfc00 | ocf:04X}', 'name': name, 'string_address': hex(ptr)})
    # Fixed anchors independently read from the formatter's switch.
    names = {row['opcode']: row['name'] for row in rows}
    assert names['FC29'] == 'Ericsson_Write_PCM_Link_Settings'
    assert names['FC28'] == 'Ericsson_Write_PCM_Sync_Settings'
    assert names['FD06'] == 'Philips_Configure_PCM'
    assert len(rows) == 20
    report = {'MAIN_sha256': SHA, 'hardware_executed': False,
              'formatter_entry': '0x44a5c761', 'opcodes_checked': 1024,
              'commands': rows,
              'limitation': 'Names establish host stack opcode labels, not controller support or parameter semantics.'}
    (ROOT / 'research/w300-vendor-command-names.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
