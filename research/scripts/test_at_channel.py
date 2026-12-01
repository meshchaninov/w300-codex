import struct
import plistlib
import unittest
from unittest.mock import patch
import at_channel_probe as host
import se_at_channel as flash
from build_at_channel import BASE,TABLE

class ProbeTests(unittest.TestCase):
    def test_discovery_reads_child_properties_and_excludes_other_devices(self):
        roots=[{'idVendor':0x0fce,'idProduct':0xd053,'IORegistryEntryChildren':[
            {'IORegistryEntryChildren':[{'IOCalloutDevice':'/dev/cu.usbmodem21302'}]}]},
            {'idVendor':123,'idProduct':456,'IORegistryEntryChildren':[
                {'IOCalloutDevice':'/dev/cu.usbmodemPDU4_Y0023311'}]}]
        with patch.object(host.subprocess,'check_output',return_value=plistlib.dumps(roots)) as call:
            self.assertEqual(host.sony_ports(),['/dev/cu.usbmodem21302'])
            self.assertIn('-l',call.call_args.args[0])
    def test_sector_changes_are_bounded_and_preserve_working_native_code(self):
        flash.preflight()
        for base in flash.ALLOWED:
            old=flash.baseline(base);new=flash.candidate(base,old)
            start,length=(BASE-base,483) if base==flash.ALLOWED[0] else (TABLE-base,12)
            self.assertEqual(len(new),len(old))
            self.assertEqual(old[:start],new[:start]);self.assertEqual(old[start+length:],new[start+length:])
            if base==flash.ALLOWED[0]:self.assertEqual(new[0x3c000:0x3c260],old[0x3c000:0x3c260])
            corrupt=bytearray(old);corrupt[100]^=1
            with self.assertRaises(ValueError):flash.candidate(base,bytes(corrupt))
    def test_flash_scope_and_recovery_images(self):
        for base in flash.ALLOWED:
            old=flash.baseline(base)
            self.assertEqual(b''.join(d for _,d,_ in flash.blocks(flash.babe(base,old))),old)
        for base in (0x44000000,0x44540000,0x45c00000):
            with self.assertRaises(ValueError):flash.babe(base,bytes(flash.SECTOR))
    def test_four_transactions_only_and_binary_patterns(self):
        calls=[]
        class Fake:
            def query(self,cmd):
                calls.append(cmd)
                if cmd=='AT':data=''
                elif cmd=='AT+CGMI':data='Sony Ericsson'
                elif cmd=='AT+CGMR':data='R4EA031 prgCXC1123260_GENERIC_JE'
                else:
                    a=list(map(int,cmd.split('=')[1].split(',')))
                    if a[0]==0:data='+ECODEX:1,64,16'
                    elif a[0]==1:data=f'+ECODEX:1,{a[1]:04x},'+struct.pack('>8H',*a[2:]).hex()
                    else:data=f'+ECODEX:2,{a[1]:04x},'+bytes((a[1]+i*73+(i>>2))&255 for i in range(64)).hex()
                return '\r\n'+data+'\r\nOK\r\n'
        self.assertEqual(len(host.transactions(Fake(),pause=lambda _:None)),4)
        self.assertEqual(len(calls),7)
        self.assertTrue(all(host.command_allowed(c) for c in calls))
        for command in ('ATD123','AT*EOBEX','AT*ECODEX=2,1\rATD123','AT*ECODEX=1,'+'1,'*100):
            self.assertFalse(host.command_allowed(command))
    def test_failure_stops_without_retry(self):
        calls=[]
        class Fake:
            def query(self,cmd):calls.append(cmd);raise TimeoutError('disconnect')
        with self.assertRaises(TimeoutError):host.transactions(Fake(),pause=lambda _:None)
        self.assertEqual(calls,['AT'])
    def test_unrelated_device_rejected_before_open(self):
        with patch.object(host,'sony_ports',return_value=['/dev/cu.usbmodem21302']),patch.object(host.os,'open') as op:
            with self.assertRaises(ValueError):host.Serial('/dev/cu.usbmodemPDU4_Y0023311')
            op.assert_not_called()

if __name__=='__main__':unittest.main()
