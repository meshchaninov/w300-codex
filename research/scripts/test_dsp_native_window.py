"""Execute the original DSP window reader/writer, with only MMIO simulated.

This verifies ARM-side ABI, packing and transaction traces, NOT DSP bus address
decoding. In particular, writer start+1 and reader start are deliberately not
normalized into a fictional common DSP-memory model.
"""
import hashlib
import json
import struct
import unittest
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from extract_dsp_images import BASE, SHA, STARTS, parse

ROOT = Path(__file__).resolve().parents[1]
WINDOW = 0xFA040000
CONTROL, ADDRESS, DATA = WINDOW + 0x24, WINDOW + 0x28, WINDOW + 0x2C
BUFFER, STACK, STOP = 0x100000, 0x110000, 0x111000
WRITER, READER = 0x44CE2734, 0x44CE27A4
MASK = 0x7FFFFF
P = lambda x: struct.pack('<I', x)


class Machine:
    def __init__(self, raw, read_value=0xA5C35A3C, delay=0, stuck=False):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        size = (len(raw) + 4095) & ~4095
        u.mem_map(BASE, size)
        u.mem_write(BASE, raw)
        u.mem_map(BUFFER, 0x12000)
        u.mem_map(WINDOW, 4096)
        self.read_value, self.delay, self.stuck = read_value, delay, stuck
        self.address = 0
        self.pending = False
        self.polls = 0
        self.command_polls = 0
        self.trace = []
        u.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=WINDOW, end=WINDOW + 4095)
        u.hook_add(UC_HOOK_MEM_READ, self.read, begin=WINDOW, end=WINDOW + 4095)
        u.hook_add(UC_HOOK_CODE, self.code)

    def code(self, u, address, size, _):
        assert WRITER <= address < 0x44CE2796 or READER <= address < 0x44CE27E0, hex(address)

    def write(self, u, _, address, size, value, __):
        assert size == 4 and address in (CONTROL, ADDRESS, DATA)
        self.trace.append(('write', address, value))
        if address == ADDRESS:
            assert not self.pending
            self.address = value
        elif address == CONTROL:
            assert not self.pending and value in (1, 2)
            self.pending = True
            self.command_polls = 0

    def read(self, u, _, address, size, value, __):
        assert size == 4 and address in (CONTROL, DATA)
        if address == CONTROL:
            assert self.pending
            self.polls += 1
            self.command_polls += 1
            if not self.stuck and self.command_polls > self.delay:
                self.pending = False
                u.mem_write(CONTROL, P(0))
        else:
            assert not self.pending
            u.mem_write(DATA, P(self.read_value))
            self.trace.append(('read', DATA, self.read_value))

    def call(self, entry, address, words, payload=b'', count_limit=200000):
        u = self.u
        u.mem_write(BUFFER, payload or b'\0\0')
        preserved = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7)
        for i, reg in enumerate(preserved):
            u.reg_write(reg, 0xABCDE000 + i)
        for reg, value in ((UC_ARM_REG_R0, address), (UC_ARM_REG_R1, words), (UC_ARM_REG_R2, BUFFER), (UC_ARM_REG_SP, STACK), (UC_ARM_REG_LR, STOP | 1)):
            u.reg_write(reg, value)
        u.emu_start(entry | 1, STOP, count=count_limit)
        returned = u.reg_read(UC_ARM_REG_PC) == STOP
        if returned:
            assert u.reg_read(UC_ARM_REG_SP) == STACK
            assert all(u.reg_read(reg) == 0xABCDE000 + i for i, reg in enumerate(preserved))
        return returned


def expected_writer(address, words, old_value=0xA5C35A3C):
    trace = []
    for i in range(0, len(words), 2):
        a = (address + 1 + i) & MASK
        value = words[i] << 16
        if i + 1 == len(words):
            trace += [('write', ADDRESS, a), ('write', CONTROL, 2), ('read', DATA, old_value)]
            value |= old_value & 65535
        else:
            value |= words[i + 1]
        trace += [('write', ADDRESS, a), ('write', DATA, value), ('write', CONTROL, 1)]
    return trace


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (ROOT / 'build/main.raw').read_bytes()
        assert hashlib.sha256(cls.raw).hexdigest() == SHA

    def test_writer_abi_even_odd_empty_and_address_mask(self):
        for address in (0, 0x80, 0x81, 0x2E2C, 0x7FFFFE, 0x7FFFFF, 0x800000):
            for n in range(10):
                with self.subTest(address=address, n=n):
                    words = [(0x1234 + i * 0x1021) & 65535 for i in range(n)]
                    m = Machine(self.raw)
                    self.assertTrue(m.call(WRITER, address, n, struct.pack('<' + 'H' * n, *words)))
                    self.assertEqual(m.trace, expected_writer(address, words))

    def test_reader_abi_and_partial_last_word(self):
        for address in (0x80, 0x81, 0x2E2C, 0x7FFFFF):
            for n in range(6):
                m = Machine(self.raw)
                self.assertTrue(m.call(READER, address, n, b'\xDE\xAD' * (n + 1)))
                expected = [0xA5C3 if i % 2 == 0 else 0x5A3C for i in range(n)]
                self.assertEqual(bytes(m.u.mem_read(BUFFER, 2 * n)), struct.pack('<' + 'H' * n, *expected))
                self.assertEqual(bytes(m.u.mem_read(BUFFER + 2 * n, 2)), b'\xDE\xAD')
                self.assertEqual([v for op, a, v in m.trace if op == 'write' and a == ADDRESS], [(address + i) & MASK for i in range(0, n, 2)])
                self.assertTrue(all(v == 2 for op, a, v in m.trace if op == 'write' and a == CONTROL))

    def test_original_writer_uses_all_extracted_section_lengths(self):
        sections = 0
        # This verifies native transactions, unlike extract_dsp_images.native,
        # which intercepts the writer before it executes.
        m = Machine(self.raw)
        for start in STARTS:
            rows, _ = parse(self.raw, start)
            for row in rows:
                m.trace.clear()
                words = struct.unpack('<' + 'H' * row['words'], row['data'])
                self.assertTrue(m.call(WRITER, row['word_address'], row['words'], row['data'], count_limit=2000000))
                self.assertEqual(m.trace, expected_writer(row['word_address'], words))
                sections += 1
        self.assertEqual(sections, 346)

    def test_native_waits_until_completion(self):
        m = Machine(self.raw, delay=7)
        self.assertTrue(m.call(WRITER, 0x2E2C, 1, struct.pack('<H', 0x0800)))
        self.assertEqual(m.polls, 16)
        self.assertEqual(m.trace, expected_writer(0x2E2C, [0x0800]))

    def test_native_writer_has_no_timeout(self):
        m = Machine(self.raw, stuck=True)
        self.assertFalse(m.call(WRITER, 0x2E2C, 2, struct.pack('<HH', 0x0800, 0x0200), count_limit=2000))
        self.assertTrue(m.pending)
        self.assertGreater(m.polls, 100)
        self.assertEqual(m.trace, expected_writer(0x2E2C, [0x0800, 0x0200]))


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    report = {
        'passed': result.wasSuccessful(), 'tests': result.testsRun,
        'MAIN_sha256': SHA, 'hardware_executed': False,
        'original_ARM_reader_writer_executed': True, 'MMIO_simulated': True,
        'DSP_bus_address_decoding_verified': False,
        'writer_register_address': '(requested_word + 1 + pair_offset) & 0x7fffff',
        'reader_register_address': '(requested_word + pair_offset) & 0x7fffff',
        'packed_words': 'first in high16, second in low16',
        'odd_write': 'read command2 at writer address; retain low16; write command1',
        'native_timeout': False, 'extracted_sections_checked': 346,
    }
    (ROOT / 'research/w300-dsp-native-window-verification.json').write_text(json.dumps(report, indent=2) + '\n')
    raise SystemExit(not result.wasSuccessful())
