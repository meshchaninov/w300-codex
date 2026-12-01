"""Offline execution of controller PCM signal forwarding and cache handlers."""
import json
import struct
from analyze_bt_pcm_commands import ROM, VALID, ROOT, REGS
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

def machine(signal, value):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    u.mem_map(0, 0x48000); u.mem_write(0, ROM)
    u.mem_map(0x1000000, 0x10000); u.mem_map(0x50000, 4096)
    u.mem_write(0x1008000, struct.pack('<II', signal, value))
    u.mem_write(0x1005d80, struct.pack('<I', 6))
    u.reg_write(UC_ARM_REG_R0, 0x1008000)
    u.reg_write(UC_ARM_REG_SP, 0x1009800)
    u.reg_write(UC_ARM_REG_LR, 0x50001)
    return u

def forward(signal, value):
    u = machine(signal, value); sent = []
    def hook(u, a, size, data):
        if a == 0x50000: u.emu_stop(); return
        if a == 0x35208:
            assert u.reg_read(UC_ARM_REG_R0) == 8
            u.reg_write(UC_ARM_REG_R0, 0x1008100)
        elif a == 0x35594:
            pointer, pid = [u.reg_read(r) for r in REGS[:2]]
            address = struct.unpack('<I', u.mem_read(pointer, 4))[0]
            sent.append({'pid': pid, 'bytes': bytes(u.mem_read(address, 8)).hex()})
        else:
            assert 0x1b020 <= a < 0x1b744 and all(VALID[a:a+size]), hex(a)
            return
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE, hook); u.emu_start(0x1b021, 0x50000, count=1000)
    assert len(sent) == 1
    return sent[0]

def dispatch(signal):
    u = machine(signal, 1); path = []
    def hook(u, a, size, data):
        path.append(a)
        if a in (0x20fac, 0x20fc0, 0x20f78): u.emu_stop(); return
        assert 0x3f938 <= a < 0x40484 and all(VALID[a:a+size]), hex(a)
    u.hook_add(UC_HOOK_CODE, hook); u.emu_start(0x3f94d, 0x50000, count=1000)
    return path

def cache(value):
    u = machine(0xc2b, value)
    def hook(u, a, size, data):
        if a == 0x50000: u.emu_stop(); return
        assert 0x20fac <= a < 0x20fbc and all(VALID[a:a+size]), hex(a)
    u.hook_add(UC_HOOK_CODE, hook); u.emu_start(0x20fad, 0x50000, count=1000)
    return u.mem_read(0x1005174, 1)[0]

def main():
    routes = []; count = 0
    for signal, out, handler in ((0xb6, 0xc2b, 0x20fac), (0xc1, 0xc2d, 0x20fc0), (0xc4, 0xc29, 0x20f78)):
        for value in (0, 1, 4, 7, 0xff):
            sent = forward(signal, value)
            assert sent['pid'] == 6 and bytes.fromhex(sent['bytes']) == struct.pack('<II', out, value)
            count += 1
        path = dispatch(out); assert path[-1] == handler; count += 1
        routes.append({'signal': hex(signal), 'forwarded': hex(out), 'handler': hex(handler), 'path': [hex(a) for a in path]})
    for value in range(256):
        assert cache(value) == ((value ^ 1) & 7); count += 1
    result = {'passed': True, 'cases': count, 'hardware_execution': False, 'routes': routes,
              'FC07_cache': {'address': '0x01005174', 'value': '(parameter ^ 1) & 7', 'direct_MMIO_writes': False},
              'mocked': ['allocation', 'message send', 'destination PID initialized to synthetic6'],
              'limitation': 'Queued process execution emulated separately; no physical audio or register semantics established.'}
    (ROOT/'research/w300-controller-pcm-dispatch.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PCM forwarding/dispatch/cache cases passed:', count)

if __name__ == '__main__': main()
