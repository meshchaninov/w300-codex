"""Mac client against compiled ARM protocol, not a mirrored Python phone implementation."""
import unittest
from emulate_usb_voice import Machine,STATE,INPUT,REPLY,READY,link,plan,OUT
from usb_voice_host import Phone,allowed,Cancelled
import json,struct

class SerialAdapter:
    def __init__(self,m):self.m=m;self.commands=[]
    def query(self,command):
        assert allowed(command);self.commands.append(command)
        args=command.split('=',1)[1]
        if args.startswith('7,'):self.m.call('service_mailbox',self.m.env)
        return '\r\n'+self.m.at(args)+'\r\nOK\r\n'

class HostTests(unittest.TestCase):
    def setup_phone(self):
        m=Machine();source=b'#!AMR\n'+(b'\x3c'+bytes(range(31)))*400
        m.files[INPUT]=source;m.set_state(link(data=source))
        serial=SerialAdapter(m);return m,Phone(serial),source
    def test_complete_crc_verified_transfer(self):
        m,phone,source=self.setup_phone();state=phone.state()
        data,meta=phone.download(state);self.assertEqual(data,source);self.assertEqual(meta['duration_seconds'],8)
        reply=bytes(range(256))*4+b'last'
        report=phone.upload(state,reply,2000)
        self.assertEqual(m.files[REPLY],reply)
        self.assertEqual(bytes(m.u.mem_read(m.env+40,28)),link(data=reply,ms=2000)[:28])
        self.assertEqual(set(m.files),{INPUT,REPLY});self.assertEqual(report['bytes'],len(reply))
    def test_cancel_before_upload_does_not_write(self):
        m,phone,_=self.setup_phone();state=phone.state();m.set_state(link(state=0))
        with self.assertRaises(Cancelled):phone.upload(state,b'foo',1000)
        self.assertNotIn(REPLY,m.files)
    def test_corrupt_download_is_rejected(self):
        m,phone,_=self.setup_phone();state=phone.state();m.files[INPUT]=b'x'+m.files[INPUT][1:]
        with self.assertRaisesRegex(ValueError,'CRC'):phone.download(state)
    def test_stale_session_is_rejected(self):
        m,phone,_=self.setup_phone();state=phone.state();m.set_state(link(sid=2,state=1))
        with self.assertRaises(Cancelled):phone.active(state)
    def test_crashing_protocol_is_refused_before_state_query(self):
        class Old:
            def __init__(self):self.calls=[]
            def query(self,c):
                self.calls.append(c)
                return {'AT':'OK','AT+CGMI':'Sony Ericsson','AT+CGMR':'R4EA031 prgCXC1123260_GENERIC_JE','AT*ECODEX=0':'+ECODEX:2,128,64'}[c]
        old=Old()
        with self.assertRaisesRegex(ValueError,'disabled'):Phone(old).identify()
        self.assertNotIn('AT*ECODEX=3',old.calls)
    def test_disconnected_serial_cleanup_closes_fd(self):
        from unittest.mock import patch
        import at_channel_probe as transport
        import errno
        serial=transport.Serial.__new__(transport.Serial);serial.fd=17;serial.old=[0]
        with patch.object(transport.termios,'tcsetattr',side_effect=transport.termios.error(errno.ENXIO,'Device not configured')),patch.object(transport.os,'close') as close:
            serial.close();close.assert_called_once_with(17)
        self.assertIsNone(serial.fd)
    def test_command_allowlist(self):
        for s in ('ATD123','AT+CFUN=1','AT*ECODEX=1,1','AT*ECODEX=3,1','AT*ECODEX=5,1,1,0,64','AT*ECODEX=6,1,1,999999,1,1,1000'):
            self.assertFalse(allowed(s),s)
        self.assertTrue(allowed('AT*ECODEX=5,65535,65535,131008,64,'+','.join(['65535']*32)))

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(HostTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    (OUT/'host-tests.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'code_sha256':plan['code_sha256'],'host_sha256':__import__('hashlib').sha256(__import__('pathlib').Path(__file__).with_name('usb_voice_host.py').read_bytes()).hexdigest()},indent=2)+'\n')
    if not result.wasSuccessful():raise SystemExit(1)
