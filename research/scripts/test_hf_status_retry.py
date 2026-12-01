import unittest
from unittest.mock import Mock,patch
from ram_loader_host import RamPhone,ResidentError
import bt_hf_capsule_host as host
class Tests(unittest.TestCase):
 def phone(self):
  p=Mock();p.hf_status_retries=0;p.last_sequence=2
  p.state.return_value=dict(sid=1,open=1,mode=2,tag=161)
  p.command.return_value='+ERAM:D,'+bytes(128).hex();return p
 def error(self):return ResidentError(6,8,0,'Module request failed')
 def test_retry_completed_status_failure_with_fresh_state(self):
  p=self.phone();p.request.side_effect=[self.error(),128]
  with patch.object(host.time,'sleep'):host.snapshot(p,1,0,161)
  self.assertEqual(p.request.call_count,2);self.assertEqual(p.state.call_count,2);self.assertEqual(p.hf_status_retries,1)
 def test_actions_and_timeouts_never_retried(self):
  for command in (1,2,3,4,8,9,13,14,15,18,20):
   p=self.phone();p.request.side_effect=self.error()
   with self.assertRaises(ResidentError):host.snapshot(p,1,command,161)
   self.assertEqual(p.request.call_count,1)
  p=self.phone();p.request.side_effect=TimeoutError('queue pending')
  with self.assertRaises(TimeoutError):host.snapshot(p,1,0,161)
  self.assertEqual(p.request.call_count,1)
 def test_bounded_and_aborts_when_screen_changes(self):
  p=self.phone();p.request.side_effect=self.error()
  with patch.object(host.time,'sleep'):
   with self.assertRaises(ResidentError):host.snapshot(p,1,0,161)
  self.assertEqual(p.request.call_count,3)
  p=self.phone();p.request.side_effect=self.error();p.state.side_effect=[p.state.return_value,None]
  with patch.object(host.time,'sleep'):
   with self.assertRaisesRegex(RuntimeError,'screen changed'):host.snapshot(p,1,0,161)
  self.assertEqual(p.request.call_count,1)
 def test_resident_error_contains_completed_numeric_result(self):
  p=RamPhone(Mock());p.command=Mock(side_effect=['+ERAM:Q,00000001','+ERAM:R,00000006,00000000'])
  with patch('ram_loader_host.time.sleep'):
   with self.assertRaises(ResidentError) as caught:p.request(8,1,1)
  self.assertEqual((caught.exception.code,caught.exception.operation,caught.exception.value),(6,8,0))
  self.assertEqual(str(caught.exception),'Module request failed')
if __name__=='__main__':unittest.main()
