import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from probe_coreaudio_sco import restore_mac_volume

class Tests(unittest.TestCase):
 def test_absent_journal_never_invokes_helper(self):
  run=Mock();r={};restore_mac_volume(r,run);run.assert_not_called()
 def test_restoration_requires_explicit_readback_result(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';p.write_text('{}')
   for code,out,success in ((0,'{"event":"volume_recovery","restored":true}',True),
                            (0,'{"event":"volume_recovery","restored":false}',False),
                            (8,'',False),(0,'',False)):
    run=Mock(return_value=Mock(returncode=code,stdout=out))
    r={'volume_state_file':str(p)}
    if success:
     restore_mac_volume(r,run);self.assertEqual(r['volume_recovery'],'restored_and_verified')
    else:
     with self.assertRaises(RuntimeError):restore_mac_volume(r,run)
    run.assert_called_once();self.assertEqual(run.call_args.args[0][-2:],['--restore-volume-state-file',str(p)])
 def test_timeout_is_not_retried_or_hidden(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'state.json';p.write_text('{}');run=Mock(side_effect=TimeoutError('timeout'))
   with self.assertRaises(TimeoutError):restore_mac_volume({'volume_state_file':str(p)},run)
   run.assert_called_once()

if __name__=='__main__':unittest.main()
