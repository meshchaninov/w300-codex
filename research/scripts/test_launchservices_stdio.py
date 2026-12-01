"""Test FIFO readiness/EOF with a fake launcher; no Bluetooth or app launch."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from launchservices_stdio import LaunchServicesProcess
from bluetooth_ram_transport import BluetoothRamSerial, HELPER

LAUNCH = r'''
import json,os,sys
a=sys.argv
incoming=open(a[a.index('--stdin')+1],'rb',buffering=0)
outgoing=open(a[a.index('--stdout')+1],'wb',buffering=0)
def send(x):outgoing.write(json.dumps(x).encode()+b'\n')
send({'event':'ready','transport':'Bluetooth RFCOMM','audio':False})
while True:
 block=b''
 while len(block)<4096:
  chunk=incoming.read(4096-len(block))
  if not chunk:break
  block+=chunk
 if not block:break
 assert len(block)==4096 and block.endswith(b'\n')
 r=json.loads(block)
 if r['command']=='AT+CGMR':break
 send({'id':r['id'],'response':'\r\nOK\r\n'})
'''


class Tests(unittest.TestCase):
    def connect(self):
        def factory(app,args):
            return LaunchServicesProcess(app,args,launcher=[sys.executable,'-u','-c',LAUNCH])
        with patch('bluetooth_ram_transport.LaunchServicesProcess',factory):
            serial=BluetoothRamSerial(ready_timeout=3,query_timeout=1)
        self.addCleanup(serial.close)
        return serial

    def test_private_FIFOs_exchange_and_parent_EOF_reaps_app(self):
        serial=self.connect();process=serial.process;directory=Path(process.directory.name)
        self.assertEqual(directory.stat().st_mode & 0o777,0o700)
        self.assertEqual(process.input_path.stat().st_mode & 0o777,0o600)
        self.assertIsNone(process.input_hold);self.assertIsNone(process.output_hold)
        self.assertEqual(serial.query('AT'),'\r\nOK\r\n')
        serial.close()
        self.assertEqual(process.poll(),0)
        self.assertIsNotNone(process.launcher.poll())
        self.assertFalse(directory.exists())

    def test_app_EOF_is_seen_without_waiting_for_response_timeout(self):
        serial=self.connect()
        with self.assertRaises(EOFError):serial.query('AT+CGMR')
        self.assertTrue(serial.closed)
        self.assertTrue(serial.process.eof)


if __name__=='__main__':unittest.main()
