"""Run stock PCM getter/setter through a mocked register boundary. No phone IO."""
import hashlib
import json
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x44140000
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
FIELDS = ((49, 'PCMJITTER', 0xc9, 0x20), (50, 'PCM_LSBVALID', 0xc9, 0x10),
          (51, 'PCMO_TRISTATE', 0xc9, 4), (52, 'PCM_SWAP', 0xc9, 2),
          (53, 'PCM_LOOP', 0xc9, 1), (54, 'PCMDELAY', 0xca, 255))


def main():
    raw = (ROOT / 'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw) + 4095) & ~4095
    u.mem_map(BASE, size); u.mem_write(BASE, raw)
    u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_map(0x100000, 0x11000)
    calls, state = [], {'value': 0xa5, 'error': 0}
    def hook(u, address, size, data):
        if address in (0x44a91690, 0x44a916b0):
            r = [u.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)]
            calls.append((address, *r[:2], r[2] if address == 0x44a91690 else None))
            if not state['error']:
                if address == 0x44a91690:
                    state['value'] = (state['value'] & (~r[1] & 255)) | (r[2] & r[1])
                else:
                    u.mem_write(r[2], bytes([state['value'] & r[1]]))
            u.reg_write(UC_ARM_REG_R0, state['error'])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        else:
            assert (0x448ff6a4 <= address < 0x448ff6ee or
                    0x448ff768 <= address < 0x448ffbde or
                    0x448ffd6c <= address < 0x449002dc), hex(address)
    u.hook_add(UC_HOOK_CODE, hook)
    def call(entry, index, value):
        calls.clear(); u.reg_write(UC_ARM_REG_R0, index); u.reg_write(UC_ARM_REG_R1, value)
        u.reg_write(UC_ARM_REG_SP, 0x10e000); u.reg_write(UC_ARM_REG_LR, 0x110001)
        u.emu_start(entry | 1, 0x110000, count=500)
        assert u.reg_read(UC_ARM_REG_PC) == 0x110000
        assert u.reg_read(UC_ARM_REG_SP) == 0x10e000
        assert len(calls) == 1
        return u.reg_read(UC_ARM_REG_R0)
    count = 0
    for index, name, register, mask in FIELDS:
        shift = (mask & -mask).bit_length() - 1
        for value in ((0, 1, 0x55, 0xff) if mask == 255 else (0, 1)):
            state.update(value=0xa5, error=0)
            assert call(0x448ff768, index, value) == 0
            assert calls == [(0x44a91690, register, mask, value << shift)]
            assert call(0x448ffd6c, index, 0x100000) == 1
            assert calls == [(0x44a916b0, register, mask, None)]
            assert bytes(u.mem_read(0x100000, 1)) == bytes([value])
            count += 2
        state.update(value=0xa5, error=1)
        # The stock setter discards the register driver's failure return.
        assert call(0x448ff768, index, 0) == 0 and state['value'] == 0xa5
        u.mem_write(0x100000, b'\xcc')
        assert call(0x448ffd6c, index, 0x100000) == 0
        assert bytes(u.mem_read(0x100000, 1)) == b'\xcc'
        count += 2
    report = dict(MAIN_sha256=SHA, hardware_executed=False, original_ARM_calls=count,
                  setter='0x448ff769', getter='0x448ffd6d',
                  mocked_register_write='0x44a91691', mocked_register_read='0x44a916b1',
                  fields=[dict(index=i, name=n, register=hex(r), mask=hex(m)) for i,n,r,m in FIELDS],
                  setter_ignores_mocked_wrapper_error=True, getter_handles_mocked_wrapper_error=True,
                  limitation='Mock ends at register wrapper. The real wrappers also discard lower-level results and read RAM cache; see w300-codec-pcm-cache.json. Hardware identity, bus arbitration and controller direction remain unverified; no live writes.')
    (ROOT / 'research/w300-codec-pcm-registers.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{count} stock ARM calls verified; 6 PCM fields mapped; setter failure is not propagated; no hardware access')


if __name__ == '__main__':
    main()
