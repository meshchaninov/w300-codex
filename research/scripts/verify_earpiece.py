"""Emulate probe plus real W300 speaker-test wrapper, with audio backend mocked.

Verifies route/observer ABI; cannot establish audible sound or hardware routing.
"""
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import *
from build_earpiece import ROOT, OUT, BASE

plan = json.loads((OUT / 'earpiece-plan.json').read_text())
symbols = plan['symbols']
code = (OUT / 'EarpieceProbe.bin').read_bytes()
main = (ROOT / 'build/main.raw').read_bytes()
cases = []
for event, init_ok, play_ok in ((None, True, True), (0, True, True), (0, False, True), (0, True, False), (1, True, True), (2, True, True), (3, True, True)):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for page in (BASE & ~4095, 0x45012000, 0x450db000, 0x453e2000, 0x45286000, 0x454bb000, 0x100000, 0x101000):
        u.mem_map(page, 4096)
    u.mem_write(BASE, code)
    # Execute original wrapper and completion thunk from the verified MAIN.
    u.mem_write(0x45012000, main[0x45012000-0x44140000:0x45013000-0x44140000])
    ctx, interface, vtable, stack, stop = 0x100000, 0x100080, 0x100100, 0x100f00, 0x101000
    u.mem_write(interface, struct.pack('<I', vtable))
    u.mem_write(vtable + 0xa4, struct.pack('<I', 0x4501247d))
    data = bytearray(56); data[10] = event or 0
    u.mem_write(ctx, bytes(data))
    u.reg_write(UC_ARM_REG_SP, stack);u.reg_write(UC_ARM_REG_LR, stop | 1)
    u.reg_write(UC_ARM_REG_R0, ctx if event is not None else 0)
    saved = [UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11]
    for i, reg in enumerate(saved):u.reg_write(reg, 0xa000 + i)
    calls, messages = [], []
    def hook(m, address, size, _):
        if address not in (0x450db95c, 0x453e20b8, 0x45286a44, 0x454bb6e8):return
        regs = [m.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        sp = m.reg_read(UC_ARM_REG_SP)
        assert sp % 8 == 0
        if address == 0x450db95c:
            result = interface if init_ok else 0
        elif address == 0x453e20b8:
            assert regs == [0, symbols['observer'], 0x45012471, 0]
            args = struct.unpack('<10I', m.mem_read(sp, 40))
            assert args == (symbols['audio_path'], 0, 0, 0, 27, 0, 0, 0, 0, 0)
            assert bytes(m.mem_read(args[0], 60)).decode('utf-16le') == '/usb/audio/codex-reply-01.mp3\0'
            result = 0 if play_ok else 0x80000002
        elif address == 0x45286a44:
            chars = bytearray();p = regs[0]
            while bytes(m.mem_read(p, 2)) != b'\0\0':chars.extend(m.mem_read(p, 2));p += 2
            messages.append(chars.decode('utf-16le'))
            assert regs[1:3] == [0, 0xffff]
            result = 0x123456
        else:
            assert regs == [0x6fffffff, 0x123456, 0xffff, 1]
            assert bytes(m.mem_read(sp, 8)) == bytes(8)
            result = 0
        calls.append(hex(address))
        for reg in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):m.reg_write(reg, 0xdeadbeef)
        m.reg_write(UC_ARM_REG_R0, result);m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE, hook)
    u.emu_start(BASE | 1, stop, count=500)
    assert u.reg_read(UC_ARM_REG_PC) == stop and u.reg_read(UC_ARM_REG_SP) == stack
    for i, reg in enumerate(saved):assert u.reg_read(reg) == 0xa000 + i
    if event == 0:
        assert messages == ['Earpiece test' if init_ok and play_ok else 'Audio unavailable']
        assert ('0x453e20b8' in calls) == init_ok
    else:assert calls == []
    if event == 2:data[20] = 1
    assert bytes(u.mem_read(ctx, 56)) == bytes(data)
    # Exercise real completion thunk against permanent observer, and its lifetime methods.
    for entry in (0x45012471, symbols['noop'] | 1):
        u.reg_write(UC_ARM_REG_R0, symbols['observer'])
        u.reg_write(UC_ARM_REG_SP, stack);u.reg_write(UC_ARM_REG_LR, stop | 1)
        u.emu_start(entry, stop, count=20)
        assert u.reg_read(UC_ARM_REG_PC) == stop and u.reg_read(UC_ARM_REG_SP) == stack
    assert bytes(u.mem_read(BASE, len(code))) == code
    cases.append(dict(event=event, init_ok=init_ok, play_ok=play_ok, passed=True))
report = {'cases': cases, 'real_firmware_wrapper_executed': True, 'audio_backend_mocked': True, 'hardware_sound_verified': False}
(OUT / 'earpiece-emulation.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
