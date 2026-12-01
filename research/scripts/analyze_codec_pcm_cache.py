"""Trace stock PCM setters to the bus boundary and prove reads are cached.

No handset access. The bus endpoint and OSE mutex calls are mocked. Cache
register-address bytes are synthetic fixtures, not inferred hardware IDs.
"""
import hashlib
import json
from analyze_codec_pcm_registers import ROOT, BASE, SHA, FIELDS
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC


def main():
    raw = (ROOT / 'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw) + 4095) & ~4095
    u.mem_map(BASE, size); u.mem_write(BASE, raw)
    u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_map(0x100000, 0x11000)
    u.mem_map(0x4c048000, 4096); u.mem_map(0x4c05d000, 4096)
    u.mem_write(0x4c05d8c4, b'\x01\0\0\0')  # synthetic existing mutex
    calls, locks, state = [], [], {'bus_result': 0}
    def hook(u, address, size, data):
        if address in (0x44c93f64, 0x44c93f6c):
            assert u.reg_read(UC_ARM_REG_R0) == 1
            locks.append(address); result = 0
        elif address == 0x44bc07a4:
            assert u.reg_read(UC_ARM_REG_R0) == 0x94
            assert u.reg_read(UC_ARM_REG_R1) == 2
            calls.append(bytes(u.mem_read(u.reg_read(UC_ARM_REG_R2), 2)))
            result = state['bus_result']
        else:
            assert (0x448ff6a4 <= address < 0x448ffbde or
                    0x448ffd6c <= address < 0x449002dc or
                    0x44a91690 <= address < 0x44a916d6 or
                    0x44bbbd18 <= address < 0x44bbbd88 or
                    0x44bc3248 <= address < 0x44bc328a), hex(address)
            return
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE, hook)
    def call(entry, index, argument):
        calls.clear(); locks.clear()
        u.reg_write(UC_ARM_REG_R0, index); u.reg_write(UC_ARM_REG_R1, argument)
        u.reg_write(UC_ARM_REG_SP, 0x10e000); u.reg_write(UC_ARM_REG_LR, 0x110001)
        u.emu_start(entry | 1, 0x110000, count=2000)
        assert u.reg_read(UC_ARM_REG_PC) == 0x110000
        assert u.reg_read(UC_ARM_REG_SP) == 0x10e000
        return u.reg_read(UC_ARM_REG_R0)
    rows, count = [], 0
    for index, name, register, mask in FIELDS:
        cache = 0x4c0489e9 + 3 * ((register + 0x78) & 255)
        shift = (mask & -mask).bit_length() - 1
        for bus_result in (0, 1, 0xffffffff):
            state['bus_result'] = bus_result
            for value in (0, 255 if mask == 255 else 1):
                u.mem_write(cache, b'\x5e\xa5\0')  # fixture address and old value
                expected = (0xa5 & (~mask & 255)) | (value << shift)
                assert call(0x448ff768, index, value) == 0
                assert calls == [bytes([0x5e, expected])]
                assert locks == [0x44c93f64, 0x44c93f6c]
                assert bytes(u.mem_read(cache + 1, 1)) == bytes([expected])
                assert call(0x448ffd6c, index, 0x100000) == 1
                assert not calls and not locks
                assert bytes(u.mem_read(0x100000, 1)) == bytes([value])
                count += 2
        rows.append(dict(index=index, name=name, api_register=hex(register), mask=hex(mask),
                         cache_entry=hex(cache), cache_value=hex(cache + 1)))
    report = dict(MAIN_sha256=SHA, hardware_executed=False, original_ARM_calls=count,
                  fields=rows, cache_table='0x4c0489e9', cache_entry_bytes=3,
                  cache_index_formula='(api_register + 0x78) & 0xff',
                  hardware_bus_boundary='0x44bc07a5', bus_endpoint='0x94',
                  write_packet='[cache_entry[0], masked_new_value]',
                  write_result_discarded=True, cache_updated_regardless_of_bus_result=True,
                  getter_reads_hardware=False,
                  implication='Successful API result and cached readback do not prove physical PCM configuration. Register address bytes in tests are synthetic; actual bytes require a live cache snapshot.')
    (ROOT / 'research/w300-codec-pcm-cache.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{count} stock ARM calls passed; reads use RAM cache and writes discard bus result; no handset access')


if __name__ == '__main__':
    main()
