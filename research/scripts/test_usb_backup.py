"""Offline failure-path checks; no USB access."""
import struct
import unittest
from se_gdfs import BackupSession, loader_sections, model_name, packet, receive, validate_gdfs
from se_usb import USBLink


class BufferedLink(USBLink):
    def __init__(self, chunks):
        self.buffer = bytearray()
        self.chunks = iter(chunks)
    def read_usb(self, timeout=1000):
        try:
            return next(self.chunks)
        except StopIteration:
            raise TimeoutError("Fixture ended")


class Checks(unittest.TestCase):
    def test_fixed_size_model_ignores_non_string_tail(self):
        self.assertEqual(model_name('W300i\x00'.encode('utf-16-le') + b'\xff\xd8\xff'), 'W300i')
        with self.assertRaises(ValueError):
            model_name('W300i'.encode('utf-16-le'))
    def test_coalesced_and_fragmented_packets(self):
        raw = b'\x06' + packet(4, b'\x02\x00test') + packet(1, b'\x08\x00')
        link = BufferedLink([raw[:1], raw[1:3], raw[3:9], raw[9:]])
        self.assertEqual(receive(link)[:2], (4, b'\x02\x00test'))
        self.assertEqual(receive(link)[:2], (1, b'\x08\x00'))
    def test_corrupt_checksum_rejected(self):
        raw = bytearray(packet(4, b'\x02\x00data'))
        raw[7] ^= 1
        with self.assertRaisesRegex(ValueError, "checksum"):
            receive(BufferedLink([bytes(raw)]))
    def test_truncated_packet_rejected(self):
        with self.assertRaises(TimeoutError):
            receive(BufferedLink([packet(4, b'abc')[:-1]]))
    def test_invalid_prefix_rejected(self):
        with self.assertRaisesRegex(ValueError, "prefix"):
            receive(BufferedLink([b'\xff' + packet(4)]))
    def test_gdfs_count_lengths_and_duplicates(self):
        rec = struct.pack('<BHI', 2, 0xc8f, 4) + b'test'
        good = struct.pack('<I', 1) + rec
        self.assertEqual(validate_gdfs(good), {(2, 0xc8f): b'test'})
        for bad in (good[:-1], good+b'\x00', struct.pack('<I', 2)+rec,
                    struct.pack('<I', 2)+rec+rec, b'\x00'*4):
            with self.assertRaises(ValueError):
                validate_gdfs(bad)
    def test_write_commands_blocked_before_transport(self):
        s = object.__new__(BackupSession)
        for phase, command, data in [('production', 0x20, b'abc'), ('production', 0x3e, b''),
                                     ('cs', 4, b'\x03abcd'), ('cs', 1, b'\x0d'), ('cs', 3, b'\x0c')]:
            s.phase = phase
            with self.assertRaisesRegex(ValueError, "allowlist"):
                s.command(command, data)
    def test_wrong_identity_blocked(self):
        with self.assertRaises(ValueError):
            BackupSession(None, {'phone_cid': 50})
    def test_pinned_loader_files(self):
        self.assertEqual(tuple(map(len, loader_sections('production'))), (896, 6532, 35588))
        self.assertEqual(tuple(map(len, loader_sections('cs'))), (896, 6520, 479921))


if __name__ == '__main__':
    unittest.main()
