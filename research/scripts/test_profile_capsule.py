"""Execute relocated native profile owner with explicit OSE interleavings.

Native APF file/codec effects are mocked; request ABI is independently checked
against the stock handler. Never claim acoustic success from these tests.
"""
import json
import struct
import unittest
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from test_bt_capsule import Machine as CapsuleMachine, HEAP, STATE, CODE
from test_bt_native import P, STACK, STOP
from test_bt_owner import MMI
from build_profile_capsule import build, OUT
from build_ram_loader import symbols, sha

AUC = 0x9876
CALL = '/ifs/settings/acoustic/handset_0_call.apf'
RECORD = '/ifs/settings/acoustic/farfield_rec.apf'


class Machine(CapsuleMachine):
    def call(self, name, *args):
        # Relocation/copy plus this larger owner exceeds the older 20k bound.
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), (*args,0,0,0,0)[:4]):
            self.u.reg_write(reg, val)
        self.u.reg_write(UC_ARM_REG_SP, STACK); self.u.reg_write(UC_ARM_REG_LR, STOP | 1)
        entry = CODE + self.names[name] if isinstance(name, str) else name
        self.u.emu_start(entry | 1, STOP, count=100000)
        assert self.u.reg_read(UC_ARM_REG_PC) == STOP and self.u.reg_read(UC_ARM_REG_SP) == STACK
        result = self.u.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000

    def __init__(self, blob, names, worker_names):
        wn = dict(worker_names); wn['bt_owner_entry'] = wn['bt_radio_entry']
        super().__init__(blob, names, wn)
        self.u.mem_map(0x4c048000, 0xc000)
        self.u.mem_write(0x4c0ba0bc, P(AUC))
        self.u.mem_write(0x4c04a748, P(0x448fc949) + P(0x448fca95))
        for index, name in enumerate((RECORD, CALL)):
            self.u.mem_write(0x4c04bbb8 + index * 4590, (name + '\0').encode('utf-16le'))
        self.u.mem_write(0x4c04a741, b'\0')
        self.requests = []; self.ticks = 0; self.fail_request = False; self.fail_cancel = False

    def hook(self, u, address, size, data):
        r = [u.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)]
        result = 0
        if address in (0x44149d26, 0x44149d3a):
            assert r[0] == 123 and bytes(u.mem_read(r[1], 16)) == b'codex_profile_1\0'
            result = self.env
            if address == 0x44149d3a: self.env = r[2]; result = 1
        elif address == 0x4418fce8 and r[1] == AUC:
            ptr = self.word(r[0]); n = self.allocations.pop(ptr); self.sources.pop(ptr)
            assert n == 528
            self.requests.append(bytes(u.mem_read(ptr, n))); u.mem_write(r[0], P(0))
        elif address == 0x4418fcdc and ((self.fail_request and r[1] == 0x3c5c) or (self.fail_cancel and r[1] == 0x43445812)):
            result = 0
        elif address == 0x44ca5df8:
            assert self.in_worker and r[0] == 250 and self.word(r[1]) == 0
            if self.queue: result = self.queue.pop(0)
            elif self.ticks: self.ticks -= 1
            else: self.blocked = True; u.emu_stop(); return
        else:
            return super().hook(u, address, size, data)
        u.reg_write(UC_ARM_REG_R0, result); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def state(self):
        return struct.unpack('<26I', self.u.mem_read(HEAP + 16 + 28, 104))

    def reply(self, source=AUC, tag=None, status=0, apply=True):
        packet = self.requests[-1]
        if tag is None: tag = struct.unpack_from('<I', packet, 4)[0]
        if apply:
            path = packet[10:522].decode('utf-16le').split('\0', 1)[0]
            self.u.mem_write(0x4c04a741, bytes([1 if path == CALL else 0]))
        ptr = self.allocate(528, 0x3c93, source)
        self.u.mem_write(ptr, struct.pack('<II', 0x3c93, tag) + bytes([status]) + bytes(519))
        self.queue.append(ptr); self.pump()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = build(); cls.blob = (OUT / 'capsule.ram').read_bytes()
        cls.names = symbols(OUT / 'launcher.elf'); cls.wn = symbols(OUT / 'worker.elf')

    def setUp(self): self.m = Machine(self.blob, dict(self.names), self.wn)
    def launch(self):
        self.assertEqual(self.m.event(1), 0); self.m.pump()
        self.assertEqual(self.m.state()[0], 0); self.assertEqual(self.m.state()[6], 0)
    def begin(self):
        self.launch(); self.assertEqual(self.m.command(1), 0); self.m.pump()
        self.assertEqual(self.m.state()[0], 1)
    def restore(self):
        self.m.command(2); self.m.pump(); self.assertEqual(self.m.state()[0], 3)
        self.m.reply(); self.assertEqual(self.m.state()[0], 0)
        self.assertEqual(self.m.state()[6:9], (0, 1, 0)); self.assertFalse(self.m.allocations)

    def test_request_and_paired_restore(self):
        self.begin(); m = self.m; packet = m.requests[0]
        self.assertEqual(struct.unpack_from('<II', packet), (0x3c5c, 0x435a0001))
        self.assertEqual(packet[10:522].decode('utf-16le').split('\0', 1)[0], CALL)
        self.assertEqual(packet[522:], bytes(6))
        m.reply(); self.assertEqual(m.state()[0], 2); self.restore()
        self.assertEqual(m.requests[1][10:522].decode('utf-16le').split('\0', 1)[0], RECORD)
        self.assertEqual(m.state()[9:11], (1, 1))

    def test_foreign_and_stale_replies_do_not_complete(self):
        self.begin(); m = self.m
        m.reply(source=42, apply=False); m.reply(tag=3, apply=False)
        self.assertEqual(m.state()[0], 1); self.assertEqual(len(m.requests), 1)
        m.reply(); self.restore()

    def test_cancel_pending_and_erased_module_drains_then_restores(self):
        self.begin(); m = self.m; m.event(3); m.u.mem_write(CODE, bytes(65536)); m.pump()
        self.assertEqual(len(m.requests), 1)
        m.reply(); self.assertEqual(m.state()[0], 3)
        m.reply(); self.assertEqual(m.state()[0], 0); self.assertFalse(m.allocations)

    def test_cancel_before_queued_apply_sends_nothing(self):
        self.launch(); m = self.m; m.command(1); m.event(3); m.pump()
        self.assertFalse(m.requests); self.assertEqual(m.state()[6], 0)

    def test_restore_waits_for_audio_to_close(self):
        self.begin(); m = self.m; m.reply(); m.u.mem_write(0x4c0495c2, b'\1')
        m.command(2); m.pump(); self.assertEqual(m.state()[0], 4)
        m.ticks = 3; m.pump(); self.assertEqual(len(m.requests), 1)
        m.u.mem_write(0x4c0495c2, b'\0'); m.ticks = 1; m.pump()
        self.assertEqual(m.state()[0], 3); m.reply(); self.assertEqual(m.state()[0], 0)

    def test_cancel_message_allocation_failure_still_restores_on_tick(self):
        self.begin(); m = self.m; m.reply(); m.fail_cancel = True
        m.event(3); m.ticks = 1; m.pump(); self.assertEqual(m.state()[0], 3)
        m.reply(); self.assertEqual(m.state()[0], 0)

    def test_notification_owner_accessory_and_unknown_profile_refused(self):
        for address, value in ((0x4c0495ca, b'\1'), (0x4c0495cc, P(7)), (0x4c0495d0, b'\1\0'),
                               (0x4c0495d4, P(8)), (0x4c04a748, P(0)), (0x4c04a74c, P(0)),
                               (0x4c04a738, b'\1'), (0x4c0495db, b'\1'), (0x4c0495c2, b'\1'),
                               (0x4c04a741, b'\2')):
            self.setUp(); self.launch(); m = self.m; m.u.mem_write(address, value)
            m.command(1); m.pump(); self.assertFalse(m.requests); self.assertEqual(m.state()[2], 1)

    def test_foreign_profile_change_is_not_overwritten_on_restore(self):
        self.begin(); m = self.m; m.reply(); m.u.mem_write(0x4c04a741, b'\2')
        m.command(2); m.pump(); self.assertEqual(m.state()[0], 5); self.assertEqual(len(m.requests), 1)
        self.assertEqual(m.command(1), -1)

    def test_failure_after_partial_load_attempts_one_restore(self):
        self.begin(); m = self.m; m.reply(status=6)
        self.assertEqual(m.state()[0], 3); self.assertEqual(len(m.requests), 2)
        m.reply(); self.assertEqual(m.state()[0], 0); self.assertEqual(m.state()[2], 4)

    def test_failed_restore_is_pinned_without_retry(self):
        self.begin(); m = self.m; m.reply(); m.command(2); m.pump(); m.reply(status=6)
        self.assertEqual(m.state()[0], 5); m.command(2); m.pump()
        self.assertEqual(len(m.requests), 2); self.assertEqual(m.command(1), -1)

    def test_no_retries_while_request_pending(self):
        self.begin(); m = self.m
        for _ in range(10): self.assertEqual(m.command(1), -1)
        self.assertEqual(len(m.requests), 1)

    def test_alloc_failure_never_sends_profile(self):
        self.launch(); m = self.m; m.fail_request = True; m.command(1); m.pump()
        self.assertEqual(m.state()[0], 5); self.assertFalse(m.requests)

    def test_reopen_uses_same_worker_after_restore(self):
        self.begin(); self.m.reply(); self.restore(); self.m.event(3)
        self.m.u.mem_write(STATE, bytes(108)); self.launch()
        self.assertEqual(self.m.create_count, 1); self.assertEqual(self.m.heap_allocs, 1)

    def test_firmware_guard_prevents_process_creation(self):
        self.m.u.mem_write(0x448fbd5c, P(0)); self.assertEqual(self.m.event(1), -1)
        self.assertEqual(self.m.create_count, 0)


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT / 'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(), tests=result.testsRun,
        hardware_executed=False, native_profile_effects_mocked=True,
        launcher_sha256=sha((OUT / 'capsule.ram').read_bytes())), indent=2) + '\n')
    raise SystemExit(not result.wasSuccessful())
