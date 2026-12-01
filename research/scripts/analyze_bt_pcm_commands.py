"""Execute the acquired Bbyone controller PCM HCI parser offline; no handset I/O."""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
ROM = (ROOT / 'build/bt-controller-rom/sparse.bin').read_bytes()
VALID = (ROOT / 'build/bt-controller-rom/valid.bin').read_bytes()
assert all(VALID[0x128b8:0x12930])
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)

def execute(ocf, payload):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    u.mem_map(0, 0x48000); u.mem_write(0, ROM)
    u.mem_map(0x1000000, 0x10000); u.mem_map(0x50000, 4096)
    context = 0x1000664; params = 0x1008000
    u.mem_write(context + 4, bytes([len(payload)]))
    u.mem_write(context + 10, struct.pack('<H', ocf))
    u.mem_write(context + 24, struct.pack('<I', params))
    if payload: u.mem_write(params, payload)
    u.reg_write(UC_ARM_REG_SP, 0x1009800)
    u.reg_write(UC_ARM_REG_LR, 0x50001)
    calls = []
    def hook(u, address, size, data):
        if address == 0x50000:
            u.emu_stop(); return
        if address in (0x35d40, 0x35d64, 0x3051c):
            calls.append({'function': hex(address), 'args': [u.reg_read(r) for r in REGS]})
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR)); return
        assert 0x128b8 <= address < 0x1292c, hex(address)
    u.hook_add(UC_HOOK_CODE, hook)
    u.emu_start(0x128b9, 0x50000, count=1000)
    assert u.reg_read(UC_ARM_REG_PC) == 0x50000
    return calls, u.mem_read(context, 1)[0]

def main():
    cases = 0
    for value in range(256):
        calls, credit = execute(7, bytes([value]))
        assert [(x['function'], x['args'][:2]) for x in calls] == [('0x35d40', [0xb6, value & 7]), ('0x3051c', [4, 0])]
        assert calls[1]['args'][2:] == [63, 7] and credit == 0
        cases += 1
        calls, credit = execute(0x28, bytes([value]))
        assert len(calls) == 1 and calls[0]['function'] == '0x35d40'
        assert calls[0]['args'][:2] == [0xc1, value & 15] and credit == 1
        cases += 1
    for value in (0, 1, 4, 0xff, 0x100, 0x1234, 0xffff):
        calls, credit = execute(0x29, struct.pack('<H', value))
        assert len(calls) == 1 and calls[0]['function'] == '0x35d64'
        assert calls[0]['args'][:2] == [0xc4, value] and credit == 1
        cases += 1
    for ocf, size in ((7, 0), (7, 2), (0x28, 0), (0x28, 2), (0x29, 0), (0x29, 1), (0x29, 3)):
        calls, credit = execute(ocf, bytes(size))
        assert calls == [{'function': '0x3051c', 'args': [4, 18, 63, ocf]}] and credit == 0
        cases += 1
    report = {'passed': True, 'cases': cases, 'hardware_execution': False,
              'handler': '0x128b9', 'handler_sha256': hashlib.sha256(ROM[0x128b8:0x12930]).hexdigest(),
              'FC07': {'length': 1, 'mask': 7, 'signal': '0xb6', 'complete': 'immediate before worker executes'},
              'FC28': {'length': 1, 'mask': 15, 'signal': '0xc1', 'complete': 'deferred'},
              'FC29': {'length': 2, 'byte_order': 'little', 'signal': '0xc4', 'complete': 'deferred'},
              'mocked': ['message enqueue 35d40/35d64', 'HCI complete serializer 3051c'],
              'limitation': 'Parser proof only; signal consumer, physical PCM direction and clocks not yet established.'}
    (ROOT / 'research/w300-controller-pcm-parser.json').write_text(json.dumps(report, indent=2) + '\n')
    print('Controller PCM parser cases passed:', cases)

if __name__ == '__main__': main()
