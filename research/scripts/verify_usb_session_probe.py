"""Run the diagnostic through the real W300 menu entry and MAIN AT parser offline."""
import struct
import subprocess
from pathlib import Path

import emulate_ram_loader as harness
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

out = Path(__file__).resolve().parents[1] / "build/usb-session-probe"
image = (out / "UsbSession.bin").read_bytes()
symbols = {}
for line in subprocess.check_output(["arm-none-eabi-nm", str(out / "UsbSession.elf")], text=True).splitlines():
    address, _, name = line.split()
    symbols[name] = int(address, 16)

harness.names = dict(symbols, on_close=symbols["close_screen"], end_key=symbols["back"], tick=symbols["poll"])
offset = harness.BASE - harness.MAIN_BASE
harness.patched[offset:] = image
offset = harness.TABLE - harness.MAIN_BASE
harness.patched[offset:offset + 12] = struct.pack("<III", symbols["codex_at_name"], symbols["codex_at_entry"] | 1, 0)


class Probe(harness.Machine):
    def __init__(self):
        super().__init__()
        self.store = {}
        self.at_block = 123
        self.env_calls = 0

    def hook(self, u, address, size, data):
        get = u.reg_read
        if address == 0x453dc168:
            assert get(UC_ARM_REG_R0) == 36
            result = harness.APP
        elif address == 0x4418fdf0:
            result = 23 if self.in_at else 17
        elif address == 0x4418fe28:
            result = self.at_block if get(UC_ARM_REG_R0) == 23 else 123
        elif address in (0x44149d26, 0x44149d3a):
            self.env_calls += 1
            block = get(UC_ARM_REG_R0)
            assert harness.string(u, get(UC_ARM_REG_R1)) == "codex_link2"
            if address == 0x44149d3a:
                self.store[block] = get(UC_ARM_REG_R2)
                result = 1
            else:
                result = self.store.get(block, 0)
        else:
            return super().hook(u, address, size, data)
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, get(UC_ARM_REG_LR))

    def tick(self):
        timer, = self.timers
        del self.timers[timer]
        self.call("poll", timer, harness.APP)


m = Probe()
assert m.at("0") == "+ELINK:2"
m.start()
assert m.visible[-1] == "USB conversation" and m.env_calls == 0
m.close()
assert not m.timers and not m.env_calls
for token in (1, 7834):
    m.start()
    m.tick()
    assert m.visible[-1] == "Waiting for Mac"
    m.at("1,10000", False)
    m.at("1,0", False)
    m.at_block = 987
    assert m.at(f"1,{token}") == "+ELINK:UNAVAILABLE"
    m.at_block = 123
    assert m.at(f"1,{token}") == "+ELINK:QUEUED"
    assert m.at(f"2,{token}") == "+ELINK:UNAVAILABLE"
    m.tick()
    assert m.visible[-1] == f"USB {token:04d}"
    assert m.at(f"2,{token}") == "+ELINK:ACK"
    m.close()
    assert m.at(f"2,{token}") == "+ELINK:UNAVAILABLE"
print("Verified ARM menu open/back/reopen, bounded USB round-trip, independent OS blocks and stale acknowledgements.")

from unittest.mock import patch
from usb_session_probe_host import exchange, LinkSerial


class SerialAdapter:
    def __init__(self, machine):
        self.machine = machine
        self.commands = []

    def query(self, command):
        self.commands.append(command)
        assert LinkSerial.command_allowed(command)
        known = {"AT": "OK", "AT+CGMI": "Sony Ericsson", "AT+CGMR": "R4EA031 prgCXC1123260_GENERIC_JE"}
        if command in known:
            return known[command]
        if self.machine is None:
            return "+ERAM:1,64,24576"
        return self.machine.at(command.partition("=")[2]) + "\r\nOK\r\n"


m.start()
m.tick()
with patch("usb_session_probe_host.time.sleep", side_effect=lambda seconds: m.tick()):
    exchange(SerialAdapter(m), 7301)
assert m.visible[-1] == "USB 7301"
m.close()
old = SerialAdapter(None)
try:
    exchange(old, 7301)
except RuntimeError:
    assert old.commands == ["AT", "AT+CGMI", "AT+CGMR", "AT*ECODEX=0"]
else:
    raise AssertionError("Old firmware accepted")
print("Mac client exchange passed; installed v1 stops at version check.")
