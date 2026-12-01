"""Exercise the actual subprocess wire adapter without Bluetooth or audio."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from bluetooth_ram_transport import BluetoothRamSerial, AtCommandRejected
from ram_loader_host import RamPhone

CHILD = r'''
import json,sys,time
mode,log=sys.argv[1:]
def emit(x): print(json.dumps(x),flush=True)
if mode=='ready_failure':
 emit({'event':'failed','error':'Permission required'});sys.exit(3)
emit({'event':'ready','transport':'Bluetooth RFCOMM','audio':False})
for line in sys.stdin:
 r=json.loads(line)
 if 'action' in r:
  with open(log,'a') as f:f.write(r['action']+'\n')
  emit({'id':r['id'],'gateway':{'phase':'connecting' if r['action']=='gateway_start' else 'closed', 'audio_proven':False}})
  continue
 c=r['command']
 with open(log,'a') as f:f.write(c+'\n')
 if mode=='timeout':time.sleep(30)
 if mode=='eof':sys.exit(0)
 if mode=='oversize':print('x'*17000,flush=True);continue
 if mode=='malformed':print('not json',flush=True);continue
 if mode=='error':emit({'id':r['id'],'error':'RFCOMM closed'});continue
 values={'AT':'','AT+CGMI':'Sony Ericsson',
 'AT+CGMR':'R4EA031 prgCXC1123260_GENERIC_JE',
 'AT*ECODEX=0':'+ERAM:3,64,24576',
 'AT*ECODEX=1':'+ERAM:S,00000003,00000001,00000001,00000064,00000f9c,00000f9c,00000000'}
 if mode=='old' and c=='AT*ECODEX=0':values[c]='+ERAM:1,64,24576'
 response='\r\n'+values.get(c,'+ERAM:Q,00000001')+'\r\nOK\r\n'
 if mode=='no_ok':response='\r\nERROR\r\n'
 emit({'id':r['id']+(1 if mode=='wrong_id' else 0),'response':response})
'''


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'commands'

    def create(self, mode='normal', **kwargs):
        serial = BluetoothRamSerial(command=[sys.executable, '-u', '-c', CHILD, mode, str(self.log)], **kwargs)
        self.addCleanup(serial.close)
        return serial

    def commands(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_cancelled_connection_never_waits_for_full_ready_timeout(self):
        import time
        began=time.monotonic()
        with self.assertRaises(InterruptedError):
            self.create(cancelled=lambda:True,ready_timeout=200)
        self.assertLess(time.monotonic()-began,6)
        self.assertEqual(self.commands(),[])

    def test_identify_then_state(self):
        with self.create() as serial:
            phone = RamPhone(serial)
            phone.identify()
            self.assertEqual(phone.version, 3)
            self.assertEqual(phone.state()['sid'], 3)
            self.assertTrue(serial.ram_protocol_verified)
        self.assertTrue(serial.closed)
        self.assertIsNotNone(serial.process.poll())

    def test_unverified_or_disallowed_sends_nothing(self):
        serial = self.create()
        for c in ('AT*ECODEX=1', 'AT*ECODEX=5,1'):
            with self.assertRaises(RuntimeError):
                serial.query(c)
        for c in ('ATD123', 'AT*ECODEX=5,0', 'AT\rATD123'):
            with self.assertRaises(ValueError):
                serial.query(c)
        self.assertEqual(self.commands(), [])

    def test_old_protocol_cannot_reach_state(self):
        serial = self.create('old')
        phone = RamPhone(serial)
        with self.assertRaisesRegex(ValueError, 'v1'):
            phone.identify()
        with self.assertRaises(RuntimeError):
            phone.state()
        self.assertNotIn('AT*ECODEX=1', self.commands())

    def test_gateway_actions_require_identification_and_do_not_claim_audio(self):
        serial = self.create()
        with self.assertRaises(RuntimeError):
            serial.gateway('start')
        self.assertEqual(self.commands(), [])
        RamPhone(serial).identify()
        self.assertEqual(serial.gateway('start')['phase'], 'connecting')
        self.assertFalse(serial.gateway('status')['audio_proven'])
        self.assertEqual(serial.gateway('close')['phase'], 'closed')
        self.assertEqual(self.commands()[-3:], ['gateway_start','gateway_status','gateway_close'])

    def test_broken_response_poisons_transport_without_retry(self):
        for mode in ('wrong_id', 'eof', 'oversize', 'malformed', 'error'):
            with self.subTest(mode=mode):
                self.log.unlink(missing_ok=True)
                serial = self.create(mode)
                with self.assertRaises((ValueError, EOFError, RuntimeError)):
                    serial.query('AT')
                self.assertTrue(serial.closed)
                with self.assertRaises(RuntimeError):
                    serial.query('AT')
                self.assertEqual(self.commands(), ['AT'])
                self.assertIsNotNone(serial.process.poll())

    def test_complete_AT_rejection_is_not_retried_and_channel_stays_open(self):
        serial = self.create('no_ok')
        with self.assertRaises(AtCommandRejected):
            serial.query('AT')
        self.assertFalse(serial.closed)
        self.assertEqual(self.commands(), ['AT'])

    def test_mutation_timeout_is_not_retried(self):
        serial = self.create('timeout', query_timeout=0.05)
        serial.ram_protocol_verified = True
        with self.assertRaises(TimeoutError):
            serial.query('AT*ECODEX=5,1')
        with self.assertRaises(RuntimeError):
            serial.query('AT*ECODEX=5,1')
        self.assertEqual(self.commands(), ['AT*ECODEX=5,1'])

    def test_startup_failure_sends_nothing(self):
        with self.assertRaisesRegex(RuntimeError, 'Permission required'):
            self.create('ready_failure')
        self.assertEqual(self.commands(), [])


if __name__ == '__main__':
    unittest.main()
