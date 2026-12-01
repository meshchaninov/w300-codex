"""Frozen installed loader + actual screen/providers in one ARM machine.

Real AT parser, RAM upload/relocation and Book stop logic execute. The same
modeled OSE, codec, Bluetooth peer and DSP peripherals as call tests apply.
No handset access. Loader bytes are frozen, never rebuilt by this test.
"""
import json
import re
import struct
import unittest
from unittest.mock import patch

from unicorn import UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_LR
import emulate_ram_loader as emu
from test_conversation_call import Machine as CallMachine, Tests as CallTests
from test_conversation_processes import MMI
from test_bt_native import CODE, P, REGS
from test_ram_loader_host import Adapter
from build_conversation_providers import build as providers
from build_conversation_screen import build as screen_build
from build_ram_loader import ROOT, BASE, TABLE, sha
from ram_loader_host import RamPhone
from conversation_ram_host import ConversationHost, Bundle

OUT = ROOT / 'build/conversation-resident-test'
HOST, SHARED, GUI = 0x600000, 0x601000, 0x610000
STATE_OFFSET = 49400


class Machine(CallMachine):
    def __init__(self, library, names, manifest, screen, loader):
        self.loader_ready = False
        super().__init__(library, names, manifest)
        self.screen = screen
        self.loader_names = dict(loader['symbols'])
        if 'service' not in self.loader_names:
            self.loader_names['service'] = next(v for k, v in self.loader_names.items() if k.startswith('service.constprop.'))
        self.u.mem_map(HOST, 0x20000)
        binary = (ROOT / 'build/bt-owner-loader-v4/RamLoader.bin').read_bytes()
        assert sha(binary) == loader['code_sha256'] == '6e62d8d780ebb86a3f680802e6a5f7dfdcc6105e3f9916a1ba9f5a86661079ee'
        self.patch_rom(BASE, binary)
        self.patch_rom(TABLE, bytes.fromhex(loader['table_new']))
        source = (ROOT / 'native/ram/firmware.h').read_text()
        self.gui_api = {int(a, 16) & ~1: n for n, a in re.findall(r'#define (\w+) FN\((0x[0-9a-f]+),', source)}
        self.in_at = False
        self.output = []
        self.visible = []
        self.texts = {}
        self.ids = 100
        self.timers = {}
        self.closes = 0
        self.u.mem_write(emu.CTX, P(emu.INNER) + P(emu.DESC) + bytes(8))
        self.u.mem_write(emu.DESC, P(emu.REGISTRY) + P(emu.COUNT))
        self.u.mem_write(0x4c0462f4, P(emu.CTYPE))
        for char in range(48, 58):
            self.u.mem_write(emu.CTYPE + char * 2, struct.pack('<H', 32))
        self.loader_ready = True
        self.loader_call('conversation_entry', emu.MENU)
        self.loader_call('enter', 0, HOST)
        self.phone = RamPhone(Adapter(self))
        self.phone.identify()
        self.phone.upload(1, screen)

    def patch_rom(self, address, data):
        start = address & ~4095
        size = ((address + len(data) + 4095) & ~4095) - start
        regions = list(self.u.mem_regions())
        for page in range(start, start + size, 4096):
            if not any(begin <= page and page + 4095 <= end for begin, end, _ in regions):
                self.u.mem_map(page, 4096)
        self.u.mem_protect(start, size, UC_PROT_READ | UC_PROT_WRITE | UC_PROT_EXEC)
        self.u.mem_write(address, data)
        self.u.mem_protect(start, size, UC_PROT_READ | UC_PROT_EXEC)
        self.u.ctl_remove_cache(start, start + size)

    def hook(self, u, address, size, data):
        if not self.loader_ready:
            return super().hook(u, address, size, data)
        if BASE <= address < BASE + 6284 or HOST <= address < HOST + 0x20000:
            return
        r = [u.reg_read(reg) for reg in REGS]
        result = 0
        name = self.gui_api.get(address)
        if self.in_at:
            if address == 0x4418fdf0:
                result = 222
            elif address == 0x4418fe28:
                assert r[0] == 222
                result = 123
            elif address == 0x44149d26:
                assert r[0] == 123
                result = self.env[emu.string(u, r[1]).encode()]
            elif address == 0x44b9e440:
                text = emu.string(u, r[0]); assert text.isdecimal() and r[1:3] == [0, 10]
                result = min(int(text), 0xffffffff)
            elif address == 0x44925bf0:
                assert r[0] == emu.INNER and r[2] == 1
                u.mem_write(r[1], P(0x105000))
            elif address == 0x44912454:
                assert r[0] == 5
                result = 2
            elif address == 0x44912664:
                assert r[0] == 5 and r[2] <= 320
                self.output.append(bytes(u.mem_read(r[1], r[2])).decode()); result = 1
            elif address in (0x4492cd2c, 0x4492cd3c, 0x44912698):
                pass
            elif name or address in (0x4418fcdc, 0x4418fce8):
                raise AssertionError('AT attempted native mutation: ' + hex(address))
            else:
                return  # Execute the real firmware AT parser and formatter.
        elif name == 'ALLOC' and r[0] in (76, 53788):
            assert self.current == MMI and r[1:3] == [1, 5]
            result = HOST if r[0] == 76 else SHARED
        elif name == 'CREATE_BOOK':
            assert r[:3] == [HOST, self.loader_names['on_close'] | 1, self.loader_names['base_page']]
            u.mem_write(HOST + 4, P(r[1])); result = 1
        elif name == 'FIND_BOOK':
            assert r[0] == self.loader_names['is_ours'] | 1
        elif name == 'GOTO':
            assert r[:2] == [HOST, self.loader_names['main_page']]
        elif name == 'LIST':
            assert r[:2] == [HOST, 0]; result = GUI
        elif name == 'TEXT':
            self.ids += 1; result = self.ids
            self.texts[result] = emu.string(u, r[0], True)
        elif name == 'TITLE':
            assert r[0] == GUI; self.visible.append(self.texts[r[1]])
        elif name == 'TIMER':
            assert r[1:3] == [self.loader_names['tick'] | 1, HOST]
            self.ids += 1; result = self.ids; self.timers[result] = r[0]
        elif name == 'KILL':
            timer = int.from_bytes(u.mem_read(r[0], 2), 'little')
            self.timers.pop(timer); u.mem_write(r[0], b'\0\0')
        elif name == 'CLOSE_BOOK':
            assert r[0] == HOST; self.closes += 1
        elif name in ('LIST_COUNT', 'KEY', 'SHOW', 'GUI_FREE'):
            assert r[0] == GUI
        else:
            return super().hook(u, address, size, data)
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def run(self, address, *args):
        return self.invoke(address, *args)

    def loader_call(self, name, *args):
        return self.run(self.loader_names[name], *args)

    def at(self, args, valid=True):
        return emu.Machine.at(self, args, valid)

    def tick(self):
        timer = int.from_bytes(self.u.mem_read(HOST + 32, 2), 'little')
        self.timers.pop(timer)
        self.loader_call('tick', timer, HOST)

    def start(self):
        self.phone.request(5, self.phone.state()['sid'])
        session = self.word(SHARED + STATE_OFFSET)
        assert 0x4d000000 <= session < 0x4d100000
        self.owner = session + 16
        self.create, self.request = struct.unpack('<2I', self.u.mem_read(session + 8, 8))
        if self.field('phase') == 11:
            self.pump(self.field('pid'),1); self.pump(self.field('hf.pid'))
            self.pump(self.field('pid'),1); self.pump(self.field('dsp.audio.pid')); self.pump(self.field('route.pid'))
            self.pump(self.field('pid'),1)
        else:
            self.pump(self.field('pid'))

    def finish_Back(self):
        self.loader_call('end_key', HOST, GUI)
        before = self.closes
        self.finish()
        for _ in range(20):
            if self.closes > before: break
            self.tick()
        assert self.closes == before + 1


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.screen, _, cls.screen_plan = screen_build()
        cls.library, cls.names, cls.manifest = providers()
        cls.loader = json.loads((ROOT / 'build/bt-owner-loader-v4/plan.json').read_text())

    def setUp(self):
        self.enterContext(patch('ram_loader_host.time.sleep', lambda _: None))
        self.m = Machine(self.library, self.names, self.manifest, self.screen, self.loader)

    check_done = CallTests.check_done

    def test_Back_publishes_READY_only_after_native_DSP_SCO_cleanup(self):
        m = self.m; m.talk()
        m.loader_call('end_key', HOST, GUI)
        self.assertEqual(m.phone.state()['open'], 0)
        self.assertEqual(m.phone.state()['mode'], 3)
        for name in ('stopped_event', 'acquired_event'):
            m.loader_call(name, 0, HOST)
            self.assertEqual(m.phone.state()['mode'], 3)
        for _ in range(20): m.tick()
        self.assertEqual(m.closes, 0)
        m.finish(); self.check_done()
        for _ in range(20):
            if m.closes: break
            m.tick()
        self.assertEqual(m.closes, 1)
        state = m.phone.state()
        self.assertEqual((state['sid'], state['tag'], state['open'], state['mode']), (1, 231, 0, 1))

    def test_status_queued_before_Back_is_rejected_without_losing_cleanup_proof(self):
        m = self.m; m.talk()
        host = ConversationHost(m.phone, Bundle.load())
        host.sid = 1; host.prepared = True; host.start_attempted = True
        query = m.phone.serial.query
        injected = []
        def back_after_queue(command):
            reply = query(command)
            if command.startswith('AT*ECODEX=8,') and not injected:
                injected.append(command)
                m.loader_call('end_key', HOST, GUI)
            return reply
        m.phone.serial.query = back_after_queue
        self.assertEqual(host.termination(), {'screen_open': False, 'native_cleanup_verified': False})
        self.assertEqual(len(injected), 1)
        self.assertTrue(host.closed_status_rejection)
        self.assertEqual(m.phone.state()['error'], 1)
        m.finish(); self.check_done()
        for _ in range(20):
            if m.closes: break
            m.tick()
        self.assertEqual(host.termination(), {'screen_open': False, 'native_cleanup_verified': True})
        self.assertEqual(len(injected), 1)

    def test_second_call_reuses_RAM_bank_and_persistent_processes_after_Back(self):
        m = self.m; m.talk(); m.finish_Back(); self.check_done()
        before_state = m.phone.state()
        pids = list(m.processes); allocations = len(m.allocated)
        m.loader_call('on_close', HOST)
        m.loader_call('conversation_entry', emu.MENU)
        m.loader_call('enter', 0, HOST)
        state = m.phone.state()
        self.assertEqual((state['sid'],state['mode'],state['tag']), (2,1,231))
        self.assertEqual((state['received'],state['total']), (before_state['received'],before_state['total']))
        m.talk()
        self.assertEqual(list(m.processes),pids)
        self.assertEqual(len(m.allocated),allocations)
        m.finish_Back(); self.check_done(2)


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    OUT.mkdir(exist_ok=True)
    (OUT / 'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(), tests=result.testsRun,
        loader_sha256=Tests.loader['code_sha256'], screen_sha256=Tests.screen_plan['sha256'],
        actual_ARM_resident_screen_providers_and_MAIN_parser=True, hardware_executed=False,
        modeled=['GUI primitives', 'OSE scheduling', 'Bluetooth peer', 'codec', 'DSP MMIO/subset']), indent=2) + '\n')
    raise SystemExit(not result.wasSuccessful())
