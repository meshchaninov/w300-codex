import unittest
import subprocess
from unittest.mock import Mock
from probe_coreaudio_sco import collect_audio
class Tests(unittest.TestCase):
 def test_already_finished_process_output_is_collected(self):
  p=Mock(returncode=0);p.poll.return_value=0;p.communicate.return_value=('finished',None);r={}
  collect_audio(p,r);self.assertEqual(r,{'audio_output':'finished','audio_exit':0})
  p.terminate.assert_not_called();p.communicate.assert_called_once_with(timeout=5)
 def test_running_process_is_terminated_once_and_reaped(self):
  p=Mock(returncode=-15);p.poll.return_value=None;p.communicate.return_value=('partial',None);r={}
  collect_audio(p,r);collect_audio(p,r)
  self.assertTrue(r['audio_terminated_at_deadline']);p.terminate.assert_called_once();p.communicate.assert_called_once()
 def test_route_failure_waits_for_bounded_helper_to_finish_normally(self):
  p=Mock(returncode=0);p.poll.return_value=None;p.communicate.return_value=('io_stop',None);r={}
  collect_audio(p,r,grace_seconds=10)
  self.assertTrue(r['audio_completed_during_grace']);self.assertEqual(r['audio_exit'],0)
  p.terminate.assert_not_called();p.communicate.assert_called_once_with(timeout=10)
 def test_unresponsive_helper_is_still_bounded_and_reaped(self):
  p=Mock(returncode=-15);p.poll.return_value=None
  p.communicate.side_effect=[subprocess.TimeoutExpired('audio',10),('partial',None)];r={}
  collect_audio(p,r,grace_seconds=10)
  self.assertTrue(r['audio_grace_expired']);p.terminate.assert_called_once()
  self.assertEqual(p.communicate.call_count,2)
 def test_existing_output_and_absent_process_are_unchanged(self):
  p=Mock();r={'audio_output':'saved','audio_exit':0};collect_audio(p,r);p.poll.assert_not_called()
  collect_audio(None,r);self.assertEqual(r['audio_output'],'saved')
if __name__=='__main__':unittest.main()
