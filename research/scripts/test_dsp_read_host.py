"""Ensure a default host invocation cannot request DSP access."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import dsp_read_capsule_host as host

class Tests(unittest.TestCase):
 def test_default_only_pings_then_restores_voice(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);out=root/'capsule';out.mkdir()
   (root/'build/ram-loader').mkdir(parents=True);(root/'reports').mkdir()
   blob=b'fake verified capsule';voice=b'fake stable voice'
   (out/'capsule.ram').write_bytes(blob)
   (out/'verification.json').write_text(json.dumps({'passed':True,'launcher_sha256':host.sha(blob)}))
   (root/'build/ram-loader/voice.ram').write_bytes(voice)
   serial=Mock();phone=Mock();phone.state.return_value={'sid':1,'open':1,'mode':1}
   phone.request.return_value=host.TAG
   snap=Mock(return_value={'error':0,'hook_error':0,'busy':0,'phase':0,'outcome':2})
   with patch.multiple(host,ROOT=root,OUT=out,VOICE_SHA=host.sha(voice)), \
        patch.object(host,'RamSerial',return_value=serial), \
        patch.object(host,'RamPhone',return_value=phone), \
        patch.object(host,'snapshot',snap),patch.object(host,'validate_package'), \
        patch.object(host.time,'sleep'),patch('sys.argv',['probe','--port','synthetic']):
    host.main()
   phone.request.assert_called_once_with(5,1)
   snap.assert_called_once_with(phone,1,expected_tag=host.TAG)
   self.assertEqual(phone.upload.call_args_list[0].args,(1,blob))
   self.assertEqual(phone.upload.call_args_list[1].args,(1,voice))
   serial.close.assert_called_once()
   report=json.loads(next((root/'reports').glob('*.json')).read_text())
   self.assertEqual(report['status'],'ping_only_completed')
   self.assertFalse(report['explicit_read_requested'])
   self.assertIsNone(report['read_window_command'])

if __name__=='__main__':unittest.main()
