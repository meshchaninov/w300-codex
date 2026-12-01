"""Execute original DSP command marshalling offline. No handset access.

The numeric port is deliberately NOT labelled microphone, codec or Bluetooth:
the command ABI alone does not establish the board's physical connections.
"""
import hashlib
import json
import struct
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x44140000
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
STOP, STACK, BUFFER, SIGNAL, RESPONSE = 0x110000, 0x10e000, 0x104000, 0x105000, 0x106000


def execute(raw, entry, args, failure=None):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    size = (len(raw)+4095) & ~4095
    u.mem_map(BASE, size)
    u.mem_write(BASE, raw)
    u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_map(0x100000, 0x11000)
    u.mem_map(0x4c049000, 4096)
    packets, freed, waits = [], [], []
    allocated = 0

    def hook(u, addr, size, data):
        nonlocal allocated
        r = [u.reg_read(reg) for reg in REGS]
        if addr == 0x44ca3be8:
            result = 0x1234  # synthetic current OSE process
        elif addr == 0x449a07c0:
            allocated = r[0]
            assert allocated in (6, 10)
            result = 0 if failure == 'allocation' else BUFFER
        elif addr == 0x449a0e60:
            assert r[0] == 12 and r[1] == BUFFER and r[2] == 0
            packets.append(bytes(u.mem_read(BUFFER, allocated)).hex())
            result = int(failure == 'send')
        elif addr == 0x44ca5df8:
            waits.append(r[0])
            assert r[0] == 500
            u.mem_write(SIGNAL, struct.pack('<II', 0, RESPONSE))
            result = 0 if failure == 'timeout' else SIGNAL
        elif addr == 0x44ca5314:
            assert struct.unpack('<I', u.mem_read(r[0], 4))[0] == SIGNAL
            u.mem_write(r[0], bytes(4))
            result = 0
        elif addr == 0x449a081c:
            freed.append(r[0])
            result = 0
        else:
            assert 0x449005f4 <= addr < 0x44900764, hex(addr)
            return
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, hook)
    for reg, value in zip(REGS, (*args, 0, 0, 0, 0)[:4]):
        u.reg_write(reg, value)
    u.reg_write(UC_ARM_REG_SP, STACK)
    u.reg_write(UC_ARM_REG_LR, STOP | 1)
    u.emu_start(entry | 1, STOP, count=2000)
    assert u.reg_read(UC_ARM_REG_PC) == STOP and u.reg_read(UC_ARM_REG_SP) == STACK
    return dict(result=u.reg_read(UC_ARM_REG_R0), packets=packets, freed=freed, wait_ms=waits)


def main():
    raw = (ROOT/'build/main.raw').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == SHA
    cases = []
    for kind, opcode in ((0, 0x902), (1, 0x904)):
        row = execute(raw, 0x449006cc, (kind, 3, 2))
        assert row == dict(result=0, packets=[struct.pack('<3H', opcode, 3, 2).hex()],
                           freed=[RESPONSE], wait_ms=[500])
        cases.append(dict(kind=kind, channel=3, numeric_port=2, **row))
    for enabled in (0, 1):
        row = execute(raw, 0x449006f0, (2, 3, enabled, 0))
        assert row['packets'] == [struct.pack('<5H', 0x906, 2, 3, enabled, 0).hex()]
        assert row['result'] == 0
        cases.append(dict(sink=2, source=3, enabled=enabled, **row))
    row = execute(raw, 0x449006cc, (2, 3, 2))
    assert row == dict(result=3, packets=[], freed=[], wait_ms=[])
    failures = {}
    for failure in ('allocation', 'send', 'timeout'):
        row = execute(raw, 0x449006cc, (0, 3, 2), failure)
        assert row['result'] == 4
        assert row['freed'] == ([BUFFER] if failure == 'send' else [])
        assert row['wait_ms'] == ([500] if failure == 'timeout' else [])
        failures[failure] = row
    report = dict(MAIN_sha256=SHA, scenarios_passed=8, hardware_executed=False,
                  commands=cases, failures=failures,
                  physical_port_mapping_verified=False, SCO_bridge_implemented=False,
                  shared_response_owner='0x4c0496c4',
                  mocked=['current OSE PID', 'DSP buffer allocation/send/free', 'OSE receive/free'],
                  finding='Commands write shared response owner and block up to 500 ms. '
                          'Must be serialized in the audio owner; not callable from MMI/AT. '
                          'Numeric port assignments do not establish codec or Bluetooth wiring.')
    (ROOT/'research/w300-dsp-port-commands.json').write_text(json.dumps(report, indent=2)+'\n')
    print('8 original-firmware DSP marshalling scenarios passed; no hardware access')


if __name__ == '__main__':
    main()
