"""Run exact MAIN session gain getter; mock only session lookup.

Confirms signed dB/class offsets and missing-handle behavior. Does not emulate
the physical mixer or establish why real earpiece output becomes inaudible.
"""
import json
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import *
from build_conversation_probe import ROOT, sha

raw = (ROOT/'build/main.raw').read_bytes()
assert sha(raw) == '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
u.mem_map(0x44140000, (len(raw)+4095)&~4095)
u.mem_write(0x44140000, raw)
u.mem_map(0x100000, 0x11000)
SESSION, OUT, SP, STOP = 0x100000, 0x101000, 0x10f000, 0x110000
exists = True

def lookup(m, address, size, _):
    if address != 0x453dfaac:
        return
    assert m.reg_read(UC_ARM_REG_R0) == 42
    for reg in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
        m.reg_write(reg, 0xdeadbeef)
    m.reg_write(UC_ARM_REG_R0, SESSION if exists else 0)
    m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR))

u.hook_add(UC_HOOK_CODE, lookup)
cases = []
for gain, cls, exists in ((-9, 3, True), (-96, 3, True), (0, 1, True), (0, 0, False)):
    original = bytes(range(64))
    original = original[:12] + bytes([gain&255, cls]) + original[14:]
    u.mem_write(SESSION, original)
    u.mem_write(OUT, b'\xaa\xbb\xcc\xdd')
    u.reg_write(UC_ARM_REG_SP, SP)
    u.reg_write(UC_ARM_REG_LR, STOP|1)
    for reg, value in ((UC_ARM_REG_R0, 42), (UC_ARM_REG_R1, OUT+1), (UC_ARM_REG_R2, OUT+2)):
        u.reg_write(reg, value)
    u.emu_start(0x453e0f3d, STOP, count=1000)
    assert u.reg_read(UC_ARM_REG_PC) == STOP and u.reg_read(UC_ARM_REG_SP) == SP
    expected = b'\xaa' + bytes([gain&255, cls]) + b'\xdd' if exists else b'\xaa\xbb\xcc\xdd'
    assert bytes(u.mem_read(OUT, 4)) == expected
    assert bytes(u.mem_read(SESSION, 64)) == original
    assert u.reg_read(UC_ARM_REG_R0) == (0 if exists else 0x80000080)
    cases.append({'gain_db': gain, 'class': cls, 'handle_exists': exists, 'passed': True})

report = {'cases': cases, 'main_sha256': sha(raw), 'getter': '0x453e0f3d',
          'session_lookup_mocked': True, 'hardware_verified': False}
(ROOT/'reports/conversation-gain-emulation.json').write_text(json.dumps(report, indent=2)+'\n')
print('Exact MAIN gain getter: 4 checks passed; session lookup mocked.')
