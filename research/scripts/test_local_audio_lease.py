import sys,tempfile,unittest
from pathlib import Path
from local_audio_lease import LocalAudioLease

class Tests(unittest.TestCase):
    def test_stop_retains_endpoint_until_explicit_native_cleanup_release(self):
        code="import sys;print('{\"event\":\"stream_started\",\"input\":0,\"output\":0}',file=sys.stderr,flush=True);sys.stdout.buffer.write(b'microphone discarded');sys.stdout.flush();sys.stdin.buffer.read();print('{\"event\":\"stream_finished\"}',file=sys.stderr,flush=True)"
        with tempfile.TemporaryDirectory() as folder:
            lease=LocalAudioLease(Path(folder),[sys.executable,'-c',code])
            try:
                lease.command('start');lease.wait('audio_ready',2)
                lease.command('stop')
                self.assertIsNone(lease.process.poll())
                self.assertFalse(lease.process.stdin.closed)
                self.assertIsNone(lease.process.stdout)
            finally:lease.reap()
            self.assertEqual(lease.process.returncode,0)
            self.assertIn('stream_finished',lease.seen)
            self.assertNotIn(b'microphone discarded',lease.path.read_bytes())

if __name__=='__main__':unittest.main()
