"""Stock top-level shared AUC open/close, using exact MAIN on an ARM emulator.

DSP query/transport/gain conversion and tracing are mocked; hardware is not used.
Cached native feature values are fixtures, not measurements from the handset.
"""
import json
import struct
import unittest
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_LR
from test_auc_shared_sink import Stock, ROOT, SHA, STACK, OUT, SLOTS, MATRIX

TABLE = 0x4c0494f8


class Lifecycle(Stock):
    def __init__(self, mode=1):
        super().__init__(mode)
        self.u.mem_write(TABLE, bytes.fromhex('01 01 00 00 ff 00 ff 00 00 00 00 00') +
                         struct.pack('<II', 0x70000001, 65821))
        self.u.mem_write(TABLE+202, b'\1')
        # The feature getters execute stock code with initialized cached flags.
        self.u.mem_write(0x4c0496bc, struct.pack('<I', 0x46))

    def hook(self, u, address, size, data):
        if address == 0x44bfe668:  # Debug trace, no routing side effects.
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if (0x448fb644 <= address < 0x448fb91c or
            0x448fb928 <= address < 0x448fba70 or
            0x448fc314 <= address < 0x448fc3e2 or
            0x448fc3e8 <= address < 0x448fc480 or
            0x448fcef0 <= address < 0x448fcf4c or
            0x448feab0 <= address < 0x448feac4 or
            0x448feae8 <= address < 0x448feafc or
            0x448fec34 <= address < 0x448fec48):
            return
        return super().hook(u, address, size, data)

    def open(self):
        self.u.mem_write(STACK, struct.pack('<5I', 0, (-9)&0xffffffff, OUT, 0x12345678, 65762))
        return self.call(0x448fb644, 0, -1, -2, 0)


class Tests(unittest.TestCase):
    def test_stock_open_close_preserves_owned_path(self):
        for mode in (1, 2):
            with self.subTest(mode=mode):
                m = Lifecycle(mode)
                original = bytes(m.u.mem_read(TABLE, 20))
                self.assertEqual(m.open(), 0)
                self.assertEqual(bytes(m.u.mem_read(TABLE, 20)), original)
                self.assertEqual(m.u.mem_read(TABLE+202, 1), b'\2')
                self.assertEqual(m.u.mem_read(OUT+1, 5), b'\0\1\xff\0\xff')
                self.assertEqual(m.u.mem_read(TABLE+36, 4), struct.pack('<I', 65762))
                self.assertEqual(m.u.mem_read(MATRIX+20, 2), b'\1\xf7')
                self.assertEqual(m.call(0x448fb928, OUT, 0), 0)
                self.assertEqual(bytes(m.u.mem_read(TABLE, 20)), original)
                self.assertEqual(m.u.mem_read(TABLE+202, 1), b'\1')
                self.assertEqual(m.u.mem_read(TABLE+20, 1), b'\0')
                self.assertEqual(m.u.mem_read(SLOTS+3, 5), b'\0\0\xff\xff\xff')
                self.assertEqual(m.u.mem_read(SLOTS+9, 2), b'\1\0')
                self.assertEqual(m.u.mem_read(SLOTS+16, 1), b'\1')
                self.assertEqual(m.u.mem_read(MATRIX, 4), b'\1\xf7\0\0')
                self.assertFalse(any(kind == 'port' for kind, args in m.calls))
                self.assertTrue(all(args[:2] == (0, 1) for kind, args in m.calls
                                    if kind in ('gain', 'link')))
                self.assertEqual([args for kind, args in m.calls if kind == 'codec_configuration'],
                                 [(0, 1, 1), (0, 1, 1)])

    def test_twenty_secondary_sounds_do_not_accumulate_paths_or_close_microphone(self):
        for mode in (1, 2):
            m = Lifecycle(mode)
            original = bytes(m.u.mem_read(TABLE, 20))
            for cycle in range(20):
                with self.subTest(mode=mode, cycle=cycle):
                    m.calls.clear()
                    self.assertEqual(m.open(), 0)
                    self.assertNotEqual(m.u.mem_read(OUT, 1), original[1:2])
                    self.assertEqual(m.call(0x448fb928, OUT, 0), 0)
                    self.assertEqual(m.u.mem_read(TABLE+202, 1), b'\1')
                    self.assertEqual(bytes(m.u.mem_read(TABLE, 20)), original)
                    self.assertEqual(m.u.mem_read(MATRIX, 4), b'\1\xf7\0\0')
                    self.assertEqual(m.u.mem_read(MATRIX+20, 1), b'\0')
                    self.assertFalse(any(kind == 'port' for kind, args in m.calls))
                    self.assertTrue(all(args[:2] == (0, 1) for kind, args in m.calls
                                        if kind in ('gain', 'link')))


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (ROOT/'research/w300-auc-shared-lifecycle.json').write_text(json.dumps(dict(
        passed=result.wasSuccessful(), tests=result.testsRun, MAIN_sha256=SHA,
        hardware_access=False, DSP_executed=False,
        open_entry='0x448fb644', close_entry='0x448fb928',
        input=dict(priority=0, source=-1, sink=-2, frequency=0, flag=0,
                   gain_db=-9, sender=65762, existing_paths=1, mixer_modes=[1, 2]),
        finding='Full stock admission, allocation, linking, bookkeeping and close preserve owned mic0/ear0 path for this fixture; twenty repeats per mixer mode retain one owned path.',
        limitations=['DSP transport, query and gain conversion mocked',
                     'Debug tracing mocked',
                     'Cached feature flags are fixtures; concurrency not modeled',
                     'No DSP code execution, hardware timing, or acoustic evidence']), indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
