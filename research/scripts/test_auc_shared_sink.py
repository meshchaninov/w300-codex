"""Execute stock mono shared-sink operations; no handset or DSP execution.

Only DSP transport/query and gain conversion are substituted. This proves
which slots/matrix edges stock ARM targets, not DSP timing or audio quality.
"""
import hashlib
import json
import struct
import unittest
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

ROOT = Path(__file__).resolve().parents[1]
BASE, SLOTS, MATRIX = 0x44140000, 0x4c04966c, 0x4c0495e0
STACK, STOP, OUT = 0x10e000, 0x110000, 0x100000
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
SHA = '968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'


class Stock:
    def __init__(self, mixer_mode=1):
        raw = (ROOT / 'build/main.raw').read_bytes()
        assert hashlib.sha256(raw).hexdigest() == SHA
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        size = (len(raw)+4095) & ~4095
        u.mem_map(BASE, size); u.mem_write(BASE, raw)
        u.mem_protect(BASE, size, UC_PROT_READ | UC_PROT_EXEC)
        u.mem_map(0x100000, 0x11000); u.mem_map(0x4c049000, 4096)
        self.calls = []
        u.mem_write(SLOTS, bytes([6, 4, mixer_mode, 0, 0, 255, 255, 255, 2]))
        u.mem_write(SLOTS+9, b'\1'); u.mem_write(SLOTS+16, b'\1')
        u.mem_write(MATRIX, b'\1\xf7\0\0')  # Existing mic0 -> ear0.
        u.mem_write(OUT, b'\xff'*4)
        u.hook_add(UC_HOOK_CODE, self.hook)

    def hook(self, u, address, size, data):
        args = tuple(u.reg_read(r) for r in REGS)
        result = 0
        if address == 0x44900b38:  # DSP source descriptor query: available.
            self.calls.append(('source_query', args[:1]))
            u.mem_write(args[1], bytes(30))
        elif address in (0x449006cc, 0x449006f0, 0x44900770):
            self.calls.append(({0x449006cc:'port', 0x449006f0:'link', 0x44900770:'gain'}[address], args))
        elif address == 0x448ff578:  # dB -> DSP gain conversion only.
            result = 0x1000
        elif address == 0x448ffbe8:
            self.calls.append(('codec_configuration', args[:3]))
        elif (0x448fcf4c <= address < 0x448fd4c0 or
              0x448fd59c <= address < 0x448fd6c0 or
              0x448fd7b8 <= address < 0x448fd840 or
              0x448fd8ec <= address < 0x448fd928 or
              0x448fddc4 <= address < 0x448fdf38 or
              0x448fdfbc <= address < 0x448fe09c or
              0x448fc93c <= address < 0x448fc944 or
              0x448fc534 <= address < 0x448fc570 or
              0x44c0dbb0 <= address < 0x44c0dbbc or
              0x44157ce4 <= address < 0x44157d00):
            return
        else:
            raise AssertionError('Unexpected stock call '+hex(address))
        u.reg_write(UC_ARM_REG_R0, result)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def call(self, address, *args):
        for reg, val in zip(REGS, (*args, 0, 0, 0, 0)):
            self.u.reg_write(reg, val & 0xffffffff)
        self.u.reg_write(UC_ARM_REG_SP, STACK)
        self.u.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.u.emu_start(address | 1, STOP, count=10000)
        assert self.u.reg_read(UC_ARM_REG_PC) == STOP
        assert self.u.reg_read(UC_ARM_REG_SP) == STACK
        return self.u.reg_read(UC_ARM_REG_R0)


class Tests(unittest.TestCase):
    mixer_mode = 1
    def test_codec_refresh_uses_same_arguments_with_second_digital_source(self):
        m = Stock(self.mixer_mode); m.u.mem_write(0x4c0495c1, b'\0')
        m.call(0x448fc534)
        before = m.calls[:]; m.calls.clear()
        m.u.mem_write(SLOTS+10, b'\1')
        m.u.mem_write(0x4c0495c2, b'\2')
        m.call(0x448fc534)
        self.assertEqual(before, [('codec_configuration', (0, 1, 1))])
        self.assertEqual(m.calls, before)

    def test_second_source_allocation_and_sink_reuse_do_not_touch_physical_ports(self):
        m = Stock(self.mixer_mode); before = bytes(m.u.mem_read(SLOTS+2, 8))
        self.assertEqual(m.call(0x448fd198, -1, OUT), 0)
        self.assertEqual(m.u.mem_read(OUT, 1), b'\1')
        self.assertEqual(m.call(0x448fd07c, -2, OUT+2), 0)
        self.assertEqual(m.u.mem_read(OUT, 4), b'\1\xff\0\xff')
        self.assertEqual(m.calls, [('source_query', (1,))])
        self.assertEqual(bytes(m.u.mem_read(SLOTS+2, 8)), before)

    def test_connect_gain_and_disconnect_leave_mic_edge_and_ear_port_allocated(self):
        for feature in (0, 1):
            with self.subTest(feature=feature):
                m = Stock(self.mixer_mode); m.u.mem_write(0x4c0495c9, bytes([feature]))
                m.u.mem_write(SLOTS, b'\5'); m.u.mem_write(SLOTS+10, b'\1')
                descriptor = int.from_bytes(b'\1\xff\0\xff', 'little')
                self.assertEqual(m.call(0x448fdfbc, descriptor), 0)
                m.call(0x448fd7b8, descriptor, -9)
                m.call(0x448fd59c, descriptor)
                self.assertEqual(m.u.mem_read(MATRIX+20, 2), b'\1\xf7')
                self.assertEqual(m.u.mem_read(MATRIX, 4), b'\1\xf7\0\0')
                self.assertEqual([(kind,args[:2]) for kind,args in m.calls],
                                 [('gain',(0,1)), ('link',(0,1))])
                m.calls.clear()
                self.assertEqual(m.call(0x448fcf4c, descriptor), 0)
                self.assertEqual(m.u.mem_read(MATRIX+20, 1), b'\0')
                self.assertEqual(m.u.mem_read(MATRIX, 4), b'\1\xf7\0\0')
                self.assertEqual(m.u.mem_read(SLOTS+3, 5), b'\0\0\xff\xff\xff')
                self.assertEqual(m.u.mem_read(SLOTS+9, 2), b'\1\0')
                self.assertEqual(m.u.mem_read(SLOTS+16, 1), b'\1')
                self.assertFalse(any(kind=='port' for kind,args in m.calls))
                self.assertTrue(all(args[:2] == (0,1) for kind,args in m.calls))


class AlternateMixerTests(Tests):
    mixer_mode = 2


if __name__ == '__main__':
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c)
                               for c in (Tests, AlternateMixerTests))
    r = unittest.TextTestRunner(verbosity=2).run(suite)
    (ROOT/'research/w300-auc-shared-sink.json').write_text(json.dumps(dict(
        passed=r.wasSuccessful(), tests=r.testsRun, MAIN_sha256=SHA,
        hardware_access=False, DSP_executed=False,
        finding='Stock mono source1/sink0 allocation, link, gain and disconnect preserve physical mic0/ear0 and existing matrix edge0/0.',
        limitations=['Top-level AUC open/close effects not fully executed',
                     'DSP source query and transports mocked; no acoustic quality proof',
                     'Native table observations can race concurrent updates']), indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
