"""Run the real host/pipe protocol against ARM resident code in Unicorn.

The helper subprocess substitutes an emulated phone for IOBluetooth; no radio,
USB or microphone is opened. Native RFCOMM delivery remains a hardware check.
"""
import json
import sys
import unittest

from bluetooth_ram_transport import BluetoothRamSerial
from ram_loader_host import RamPhone, ROOT, sha

CHILD = r'''
import json,sys
from emulate_ram_loader import Machine
from test_ram_loader_host import Adapter
m=Machine();m.start();adapter=Adapter(m)
print(json.dumps({'event':'ready','transport':'Bluetooth RFCOMM','audio':False}),flush=True)
for line in sys.stdin:
 r=json.loads(line)
 try:reply={'id':r['id'],'response':adapter.query(r['command'])}
 except Exception as e:reply={'id':r['id'],'error':str(e)}
 # Adapter's identity replies intentionally omit AT framing in unit tests.
 if 'response' in reply and '\r\nOK\r\n' not in reply['response']:
  reply['response']='\r\n'+reply['response']+'\r\nOK\r\n'
 print(json.dumps(reply),flush=True)
m.close()
'''


class Tests(unittest.TestCase):
    def test_real_resident_upload_and_replace_over_local_control_pipe(self):
        from emulate_ram_loader import OUT
        with BluetoothRamSerial(command=[sys.executable, '-u', '-c', CHILD]) as serial:
            phone = RamPhone(serial)
            phone.identify()
            sid = phone.state()['sid']
            for version in (1, 2):
                blob = (OUT / f'hello-v{version}.ram').read_bytes()
                meta = phone.upload(sid, blob)
                self.assertEqual(meta['tag'], version)
                self.assertEqual(phone.request(5, sid), version)
                self.assertEqual(phone.state()['mode'], 2)
                self.assertEqual(phone.state()['tag'], version)
            phone.stop(sid)
            self.assertEqual(phone.state()['mode'], 1)
            self.assertEqual(phone.state()['sid'], sid)


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    output = ROOT / 'build/bluetooth-control/ram-protocol-verification.json'
    output.write_text(json.dumps({'passed': result.wasSuccessful(), 'tests': result.testsRun,
        'hardware_access': False, 'actual_ARM_resident_executed': True,
        'actual_native_RFCOMM_tested': False,
        'transport_sha256': sha((ROOT / 'scripts/bluetooth_ram_transport.py').read_bytes())}, indent=2) + '\n')
    if not result.wasSuccessful():
        raise SystemExit(1)
