"""Run captured first-channel PCM setup offline; never opens USB/Bluetooth.

Register effects are evidence, not electrical meanings. External synchronization
and board-control calls are recorded and mocked; all MMIO is synthetic.
"""
import hashlib
import json
import struct

from analyze_bt_pcm_commands import ROM, VALID, ROOT
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
                              UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)

RANGES = ((0xe288, 0xe2d8), (0xe3bc, 0xe5b8), (0x3647c, 0x36548),
          (0x36798, 0x367b8), (0x367d0, 0x36810), (0x38044, 0x38078))
MOCKS = (0x35330, 0x353b0, 0xcb24, 0xcd30)
PCM, CONTROL = 0x60000, 0x61000
STATE, BOARD, INHERITED = 0x100516c, 0x1009000, 0x1009100


def execute(parameter, board_kind, selector, *, active_count=0, cached=False,
            inherited_byte=0x37, initial=0xa55a, board_flag=False, close=False):
    assert parameter in range(8) and board_kind in range(4) and selector in range(3)
    assert active_count in (0, 1) and inherited_byte in range(256)
    for lo, hi in RANGES:
        assert all(VALID[lo:hi]), (hex(lo), hex(hi))
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for address, size in ((0, 0x48000), (0x1000000, 0x10000),
                          (0x50000, 4096), (PCM, 8192)):
        u.mem_map(address, size)
    u.mem_write(0, ROM)
    for address, value in ((0x1001070, PCM), (0x1000f5c, CONTROL),
                           (0x1000a34, BOARD)):
        u.mem_write(address, struct.pack('<I', value))
    u.mem_write(BOARD + 0x26, bytes([board_kind, selector | (16 if board_flag else 0)]))
    u.mem_write(STATE + 5, bytes([active_count, 0, 1, parameter ^ 1]))
    u.mem_write(0x100519c + 6, struct.pack('<H', 1 << 2))
    u.mem_write(0x100549c, bytes([int(cached), 1, 0x63]))
    u.mem_write(INHERITED, bytes([0, inherited_byte]))
    u.mem_write(PCM, struct.pack('<16H', *([initial] * 16)))
    u.mem_write(CONTROL, struct.pack('<4I', *([0x55aa55aa] * 4)))
    u.reg_write(UC_ARM_REG_R0, 0)
    u.reg_write(UC_ARM_REG_R4, INHERITED)
    u.reg_write(UC_ARM_REG_SP, 0x1009800)
    u.reg_write(UC_ARM_REG_LR, 0x50001)
    calls, writes, pcs = [], [], set()

    def code(u, address, size, _):
        if address == 0x50000:
            u.emu_stop()
            return
        if address in MOCKS:
            calls.append([hex(address), u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)])
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        assert any(lo <= address and address + size <= hi for lo, hi in RANGES), hex(address)
        assert all(VALID[address:address + size]), hex(address)
        pcs.add(address)

    def write(u, access, address, size, value, _):
        assert PCM <= address < CONTROL + 4096 or 0x1000000 <= address < 0x1010000, hex(address)
        if PCM <= address < CONTROL + 4096:
            writes.append([hex(address), size, value])

    u.hook_add(UC_HOOK_CODE, code)
    u.hook_add(UC_HOOK_MEM_WRITE, write)
    u.emu_start(0xe3bd, 0x50000, count=2000)
    assert u.reg_read(UC_ARM_REG_PC) == 0x50000
    assert u.mem_read(STATE + 5, 1)[0] == active_count + 1
    assert u.reg_read(UC_ARM_REG_R4) == INHERITED
    before_close_cache=list(u.mem_read(0x100549c, 3))
    if close:
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_LR, 0x50001)
        u.emu_start(0xe289, 0x50000, count=2000)
        assert u.reg_read(UC_ARM_REG_PC) == 0x50000
        assert u.mem_read(STATE + 5, 1)[0] == active_count
    return {'parameter': parameter, 'board_kind': board_kind, 'selector': selector,
            'active_count': active_count, 'cached': cached, 'inherited_byte': inherited_byte,
            'pcm': list(struct.unpack('<16H', u.mem_read(PCM, 32))),
            'control': list(struct.unpack('<4I', u.mem_read(CONTROL, 16))),
            'clock_cache': list(u.mem_read(0x100549c, 3)),
            'before_close_cache':before_close_cache,
            'calls': calls, 'writes': writes, 'clock_helper_entered': 0x364bc in pcs}


def main():
    cases, samples = 0, []
    for active in (0, 1):
        for parameter in range(8):
            for kind in range(4):
                for selector in range(3):
                    for cached in (False, True):
                        r = execute(parameter, kind, selector, active_count=active, cached=cached)
                        assert r['clock_helper_entered'] == (active == 0 and bool(parameter & 2))
                        if active:
                            assert not r['calls']
                            assert r['pcm'][10] == 0xa55a
                        elif not parameter & 2:
                            assert r['pcm'][10] == 0x375a
                            assert not r['calls']
                            assert r['control'][3] == 0x55aa55aa & ~0x800
                        else:
                            expected = 0x63 if cached else (0, 0xff, 0x3f)[selector]
                            assert r['pcm'][10] == expected * 256 + 0x5a
                            assert r['clock_cache'][0] == 1
                        if not active and kind == 0 and not cached:
                            samples.append(r)
                        cases += 1
    # The disabled helper path uses caller R4+1, not the clock-cache byte.
    for value in (0, 1, 0x7f, 0xff):
        r = execute(1, 0, 0, inherited_byte=value)
        assert r['pcm'][10] == value * 256 + 0x5a
        cases += 1
    # Board capability bit4 controls PCM bit15, except hardware-kind3 clears it.
    for kind in range(4):
        r = execute(3, kind, 0, initial=0, board_flag=True)
        assert bool(r['pcm'][0] & 0x8000) == (kind != 3)
        cases += 1
    for parameter in range(8):
        r=execute(parameter,0,0,initial=0,close=True)
        assert r['clock_cache'][0]==0
        assert not r['pcm'][0]&0x200
        cases+=1
    report = {'passed': True, 'cases': cases, 'hardware_execution': False,
              'ROM_ranges': [{'start': hex(lo), 'end': hex(hi),
                              'sha256': hashlib.sha256(ROM[lo:hi]).hexdigest()} for lo, hi in RANGES],
              'findings': [
                  'Only active-count zero enters the first-channel path.',
                  'FC07 bit1 selects helper 364bc versus clearing control+12 bit11.',
                  'Helper uses board+0x27 low nibble: 0=>cache 00/00, 1=>01/ff, 2=>01/3f.',
                  'Nonzero cache-valid byte skips helper reconfiguration.',
                  'Closing the last channel clears the cache-valid byte and PCM+0 bit9.',
                  'Helper byte0 sets PCM+0 bit7; byte1 sets PCM+20 high byte.',
                  'With FC07 bit1 clear, PCM+20 high byte comes from incoming R4+1; its electrical effect is unknown.',
                  'Board-kind3 clears PCM+0 bit15; other kinds set it if board+0x27 bit4 is set.'
              ],
              'limitations': ['Synthetic MMIO and board data only; no clock frequency or pin direction proved.',
                             'External lock/unlock, board register write and assertion calls mocked.',
                             'Selector2 with nonzero hardware kind reaches mocked assertion cd30; these paths do not prove valid hardware configuration.',
                             'Incoming R4 is deliberately seeded; real caller state needs tracing.',
                             'Board selector values above2 and runtime ROM patches not modeled.'],
              'samples': samples}
    (ROOT / 'research/w300-controller-pcm-first-channel.json').write_text(json.dumps(report, indent=2) + '\n')
    print('First-channel PCM cases passed:', cases)


if __name__ == '__main__':
    main()
