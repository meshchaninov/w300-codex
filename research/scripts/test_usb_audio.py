import unittest
from se_obex import Obex, header, headers, name
import hashlib
from usb_audio import validate_amr

class AudioProbeTests(unittest.TestCase):
    def test_reply_delete_packet_and_hash_guard(self):
        phone = Obex.__new__(Obex)
        phone.connection_id = 7
        phone.get = lambda filename: b'known reply'
        calls = []
        def exchange(opcode, payload, timeout):
            calls.append((opcode, headers(payload)))
            return 0xa0, b''
        phone.exchange = exchange
        with self.assertRaises(ValueError):
            phone.delete_reply_slot('wrong hash')
        self.assertEqual(calls, [])
        phone.delete_reply_slot(hashlib.sha256(b'known reply').hexdigest())
        self.assertEqual(calls, [(0x82, [(0xcb, 7),
                          (1, 'codex-reply-01.mp3\0'.encode('utf-16be'))])])

    def test_obex_mixed_headers(self):
        packet = name('Звуки') + header(0xcb, 7) + header(0x49, b'abc')
        self.assertEqual(headers(packet), [(1, 'Звуки\0'.encode('utf-16be')), (0xcb, 7), (0x49, b'abc')])

    def test_obex_rejects_truncation(self):
        for packet in (b'\x49', b'\x49\x00\x02', b'\x49\x00\x05x', b'\xcb\x00'):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                headers(packet)

    def test_amr_frame_duration(self):
        amr = b'#!AMR\n' + (b'\x3c' + b'\0' * 31) * 50
        self.assertEqual(validate_amr(amr)['duration_seconds'], 1.0)
        for bad in (amr[:-1], b'#!AMR\n', b'#!AMR\n\x64', b'RIFF'):
            with self.subTest(bad=bad[:16]), self.assertRaises(ValueError):
                validate_amr(bad)

if __name__ == '__main__':
    unittest.main()
