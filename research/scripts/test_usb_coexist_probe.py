"""Regression guard against repeating the notification-flood experiment."""
import hashlib
import unittest
from usb_coexist_probe import read_once


class CoexistenceProbeTests(unittest.TestCase):
    def test_one_get_and_close_on_success_and_failure(self):
        for fail in (False, True):
            calls = []
            class Phone:
                def __init__(self, port): calls.append('open')
                def __enter__(self): return self
                def __exit__(self, *args): calls.append('close')
                def setpath(self, folder): calls.append('path')
                def get(self, filename):
                    self_outer.assertEqual(filename, 'codex-reply-01.mp3')
                    calls.append('get')
                    if fail: raise TimeoutError('handset stalled')
                    return b'reply'
            self_outer = self
            with self.subTest(fail=fail):
                if fail:
                    with self.assertRaises(TimeoutError):
                        read_once('fake', hashlib.sha256(b'reply').hexdigest(), Phone)
                else:
                    read_once('fake', hashlib.sha256(b'reply').hexdigest(), Phone)
                self.assertEqual(calls, ['open', 'path', 'path', 'get', 'close'])


if __name__ == '__main__': unittest.main()
