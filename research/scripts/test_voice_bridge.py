import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import voice_bridge as bridge


class FakePhone:
    def __init__(self, data, bad_readback=False):
        self.data = data
        self.bad_readback = bad_readback
        self.puts = []

    def get(self, filename):
        assert filename == bridge.SLOT
        return self.data

    def put(self, filename, data):
        self.puts.append((filename, data))
        self.data = b'truncated' if self.bad_readback else data

    def delete_reply_slot(self, expected):
        assert bridge.digest(self.data) == expected
        self.data = b''

    def setpath(self, folder):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class VoiceBridgeTests(unittest.TestCase):
    def test_spoken_reply_keeps_source_name_without_url(self):
        self.assertEqual(bridge.speech_text('По [источнику](https://example.com/rate/), **пять** рублей. citeref'),
                         'По источнику, пять рублей.')

    def test_foreign_slot_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            phone = FakePhone(b'someone elses file')
            backup = Path(tmp) / 'backup.mp3'
            with self.assertRaisesRegex(ValueError, 'changed unexpectedly'):
                bridge.replace_reply(phone, b'new', bridge.digest(b'known'), backup)
            self.assertEqual(phone.puts, [])
            self.assertFalse(backup.exists())

    def test_failure_preserves_previous_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            phone = FakePhone(b'known', bad_readback=True)
            backup = Path(tmp) / 'backup.mp3'
            with self.assertRaisesRegex(ValueError, 'readback mismatch'):
                bridge.replace_reply(phone, b'new', bridge.digest(b'known'), backup)
            self.assertEqual(backup.read_bytes(), b'known')

    def test_repeated_delivery_and_next_turn_follow_hash_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            phone = FakePhone(b'initial')
            with patch.object(bridge, 'WORK', work), patch.object(bridge, 'Obex', return_value=phone), \
                    patch.object(bridge, 'INITIAL_SHA', bridge.digest(b'initial')):
                for index in (1, 2):
                    directory = work / f'turn-{index}'
                    directory.mkdir()
                    (directory / bridge.SLOT).write_bytes(f'reply {index}'.encode())
                    (directory / 'question.txt').write_text(f'question {index}')
                    (directory / 'answer.txt').write_text(f'answer {index}')
                    bridge.deliver('fake', directory)
                    bridge.deliver('fake', directory)
                self.assertEqual(len(phone.puts), 2)
                self.assertEqual(len(json.loads((work / 'history.json').read_text())), 2)
                self.assertEqual((work / 'turn-2/previous-reply.mp3').read_bytes(), b'reply 1')
                self.assertEqual(json.loads((work / 'reply-slot.json').read_text())['sha256'],
                                 bridge.digest(b'reply 2'))

    def test_failed_delivery_does_not_advance_slot_or_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / bridge.SLOT).write_bytes(b'new')
            with patch.object(bridge, 'WORK', work), \
                    patch.object(bridge, 'Obex', return_value=FakePhone(b'initial', True)), \
                    patch.object(bridge, 'INITIAL_SHA', bridge.digest(b'initial')):
                with self.assertRaises(ValueError):
                    bridge.deliver('fake', work)
            self.assertFalse((work / 'reply-slot.json').exists())
            self.assertFalse((work / 'history.json').exists())


if __name__ == '__main__':
    unittest.main()
