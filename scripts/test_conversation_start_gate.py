"""Real pipe and signal tests for the silent pre-call readiness gate; no radio."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import unittest


class StartGateTests(unittest.TestCase):
    def child(self):
        source = '''
import signal, sys, threading
from bluetooth_conversation import wait_for_start
stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
signal.signal(signal.SIGINT, lambda *_: stop.set())
print('waiting', flush=True)
print(wait_for_start(sys.stdin, stop), flush=True)
'''
        proc = subprocess.Popen([sys.executable, '-c', source],
                                cwd=Path(__file__).parent, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.close_child, proc)
        self.assertEqual(proc.stdout.readline(), b'waiting\n')
        return proc

    @staticmethod
    def close_child(proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()

    def test_idle_and_partial_command_cancel_without_newline(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            for partial in (b'', b'star'):
                with self.subTest(signal=sig, partial=partial):
                    proc = self.child()
                    if partial:
                        proc.stdin.write(partial); proc.stdin.flush()
                    os.kill(proc.pid, sig)
                    proc.wait(timeout=2)
                    self.assertEqual(proc.stdout.read(), b'False\n')
                    self.assertEqual(proc.returncode, 0)

    def test_only_complete_start_allows_microphone_preparation(self):
        for command, expected in ((b'start\n', b'True\n'),
                                  (b'start\r\n', b'True\n'),
                                  (b'stop\n', b'False\n'),
                                  (b'', b'False\n'),
                                  (b'start', b'False\n'),
                                  (b'x' * 300, b'False\n')):
            with self.subTest(command=command):
                proc = self.child()
                out, err = proc.communicate(command, timeout=2)
                self.assertEqual(out, expected, err)
                self.assertEqual(proc.returncode, 0)


if __name__ == '__main__':
    unittest.main()
