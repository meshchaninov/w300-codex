#!/usr/bin/env python3
"""Emulate ARM code with mocked ElfPack SWIs, at two relocation addresses.

This checks ABI arguments, position independence, register/stack preservation,
and the loader's image layout. It does NOT emulate Sony firmware or its UI.
Requires unicorn==2.1.4. Run build_hello.py first.
"""
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_INTR
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7
from unicorn.arm_const import UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11

root = Path(__file__).resolve().parents[1]
data = (root / "build/native/HelloCodex.elf").read_bytes()
hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
assert hdr[0][:6] == b"\x7fELF\x01\x01", "Expected ELF32 little-endian"
assert hdr[1:3] == (2, 40), "Expected ARM executable"
assert hdr[10] == 1, "ElfPack demo must have one program header"
kind, offset, addr, _, filesz, memsz, _, _ = struct.unpack_from("<IIIIIIII", data, hdr[5])
assert kind == 1 and addr == 0 and hdr[4] == 0
assert filesz == memsz and memsz < 4096
payload = data[offset:offset + filesz]
assert payload[-8:] == bytes(8), "Missing empty dynamic-constant/page counts"
results = []
for base in (0x100000, 0x320000):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(base, 4096)
    uc.mem_write(base, payload)
    uc.mem_map(0x800000, 8192)
    stop = 0x700000
    uc.mem_map(stop, 4096)
    stack = 0x801000
    uc.reg_write(UC_ARM_REG_SP, stack)
    uc.reg_write(UC_ARM_REG_LR, stop)
    preserved = [UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                 UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11]
    for i, reg in enumerate(preserved):
        uc.reg_write(reg, 0xa000 + i)
    calls = []

    def swi(machine, interrupt, _):
        pc = machine.reg_read(UC_ARM_REG_PC)
        instruction = struct.unpack("<I", machine.mem_read(pc - 4, 4))[0]
        number = instruction & 0xffffff
        assert instruction >> 24 == 0xef, "Unexpected interrupt instruction"
        regs = [machine.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                              UC_ARM_REG_R2, UC_ARM_REG_R3)]
        assert machine.reg_read(UC_ARM_REG_SP) % 8 == 0
        if number == 0x15d:
            assert regs[1:3] == [0, 0xffff]
            text = bytes(machine.mem_read(regs[0], 36)).decode("utf-16-le")
            assert text == "Hello from Codex!\0"
            result = 0x123456
        elif number == 0x257:
            assert regs == [0x6fffffff, 0x123456, 0xffff, 1]
            assert bytes(machine.mem_read(machine.reg_read(UC_ARM_REG_SP), 8)) == bytes(8)
            result = 0
        elif number == 0x8104:
            result = 0x600000
        elif number == 0x108:
            assert regs[:2] == [0x600000, base], "Deferred free must receive image base"
            result = 0
        else:
            raise AssertionError("Unexpected SWI: " + hex(number))
        calls.append(hex(number))
        # Real calls may clobber caller-saved registers.
        for r in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
            machine.reg_write(r, 0xdeadbeef)
        machine.reg_write(UC_ARM_REG_R0, result)

    uc.hook_add(UC_HOOK_INTR, swi)
    uc.emu_start(base, stop, count=128)
    assert uc.reg_read(UC_ARM_REG_PC) == stop
    assert uc.reg_read(UC_ARM_REG_R0) == 0
    assert uc.reg_read(UC_ARM_REG_SP) == stack
    for i, reg in enumerate(preserved):
        assert uc.reg_read(reg) == 0xa000 + i
    assert calls == ["0x15d", "0x257", "0x8104", "0x108"]
    results.append({"load_address": hex(base), "status": "passed", "swi_calls": calls})
print(json.dumps({"test": "ARM emulation with mocked ElfPack SWIs", "results": results,
                  "real_phone_tested": False}, indent=2))
