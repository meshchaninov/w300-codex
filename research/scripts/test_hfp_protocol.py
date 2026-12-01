"""ARM execution of HFP-HF negotiation with synthetic AG input, not a radio test."""
import struct
import unittest
from unittest.mock import patch
from emulate_ram_loader import Machine,OUT
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone

INDICATORS=b'+CIND: ("service",(0,1)),("callsetup",(0-3)),("signal",(0-5)),("call",(0,1)),("callheld",(0-2))\r\nOK\r\n'

class HfpProtocolTests(unittest.TestCase):
    def setUp(self):
        self.sleep=patch('ram_loader_host.time.sleep',lambda _:None);self.sleep.start()
        self.m=Machine();self.m.start();self.p=RamPhone(Adapter(self.m));self.p.identify()
        self.p.upload(1,(OUT/'hfp-protocol-test.ram').read_bytes());self.p.request(5,1)
        self.assertEqual(self.request(b'\0')[6:],b'AT+BRSF=0\r')
    def tearDown(self):self.sleep.stop()
    def request(self,data):
        size=self.p.request(8,1,len(data),*struct.unpack('>32H',data.ljust(64,b'\0')))
        reply=self.p.command(9,1,self.p.last_sequence)
        self.assertTrue(reply.startswith('+ERAM:D,'))
        result=bytes.fromhex(reply.split(',',1)[1]);self.assertEqual(len(result),size)
        self.assertEqual(result[5],len(result)-6);return result
    def feed(self,data,chunk=63):
        outgoing=b'';last=None
        for i in range(0,len(data),chunk):
            last=self.request(b'\1'+data[i:i+chunk]);outgoing+=last[6:]
        return last,outgoing
    def ready(self,chunk=63):
        self.assertEqual(self.feed(b'\r\n+BRSF: 55\r\nOK\r\n',chunk)[1],b'AT+CIND=?\r')
        self.assertEqual(self.feed(INDICATORS,chunk)[1],b'AT+CIND?\r')
        self.assertEqual(self.feed(b'+CIND: 1,0,5,0,0\r\nOK\r\n',chunk)[1],b'AT+CMER=3,0,0,1\r')
        self.assertEqual(self.feed(b'OK\r\n',chunk)[0][:2],bytes([5,0]))
    def test_fragmented_handshake_and_reordered_indicators(self):
        self.ready(chunk=1)
        reply,tx=self.feed(b'+CIEV: 2,1\r\n+CIEV: 4,1\r\n+CIEV: 5,2\r\n')
        self.assertEqual(reply[:6],bytes([5,0,1,1,2,0]));self.assertEqual(tx,b'')
        self.p.stop(1);self.m.close()
        self.assertFalse(self.m.files);self.assertFalse(self.m.rec);self.assertFalse(self.m.playing)
    def test_no_dial_answer_or_hangup_on_ring(self):
        self.ready();reply,tx=self.feed(b'RING\r\n+CLIP: "123",129\r\n')
        self.assertEqual(reply[0],5);self.assertEqual(tx,b'')
    def test_missing_feature_response(self):
        self.assertEqual(self.feed(b'OK\r')[0][:2],bytes([6,5]))
    def test_remote_error_and_timeout(self):
        self.assertEqual(self.feed(b'ERROR\r')[0][:2],bytes([6,3]))
        self.request(b'\0')
        self.assertEqual(self.request(b'\2'+struct.pack('<H',5000))[:2],bytes([6,4]))
    def test_overflow_is_terminal_until_reset(self):
        self.assertEqual(self.feed(b'x'*512)[0][:2],bytes([6,2]))
        self.assertEqual(self.feed(b'\r+BRSF: 55\rOK\r')[1],b'')
        self.assertEqual(self.request(b'\0')[6:],b'AT+BRSF=0\r')
    def test_invalid_peer_bytes_and_call_value(self):
        self.assertEqual(self.feed(b'\0')[0][:2],bytes([6,1]))
        self.request(b'\0');self.ready()
        self.assertEqual(self.feed(b'+CIEV: 4,2\r')[0][:2],bytes([6,1]))
    def test_duplicate_required_indicator_rejected(self):
        self.feed(b'+BRSF: 0\rOK\r')
        reply,_=self.feed(b'+CIND: ("call",(0,1)),("call",(0,1)),("callsetup",(0-3)),("callheld",(0-2))\r')
        self.assertEqual(reply[:2],bytes([6,1]))

if __name__=='__main__':unittest.main()
