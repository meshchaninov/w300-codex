"""Offline checks for the consequential temporary-boot/REST write path."""
import struct
import unittest
from unittest.mock import patch
from se_mod import ModTransport, preflight, check_hashes
from se_gdfs import checksum
from verify_main import blocks

class Link:
    def __init__(self): self.writes=[]
    def write(self,b): self.writes.append(b)

class Session:
    def __init__(self): self.link=Link(); self.report={}; self.replies=[];self.acks=0
    def chunks(self,b): self.link.write(b)
    def recv(self,expected=None,timeout=10): self.replies.append(expected);return b'\0'
    def expect(self,b):
        if b!=b'\x06': raise ValueError('Unexpected host expectation')
        self.acks+=1
    def event(self,message): pass

class ModTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.boot,cls.rest=preflight()
    def transport(self):
        s=Session()
        with patch('se_mod.preflight',return_value=(self.boot,self.rest)):
            m=ModTransport(s)
        m.kind='signed_flash'
        return s,m
    def test_usb_flag_and_exact_ranges(self):
        hdr=0x385
        self.assertEqual(struct.unpack_from('<II',self.boot,hdr+24420),(1,2))
        self.assertEqual([(a,len(d)) for a,d,_ in blocks(self.boot,True)],[(0x44140000,65536),(0x44150000,4)])
        self.assertEqual([a for a,_,_ in blocks(self.rest,True)],list(range(0x44140000,0x44180000,65536)))
    def test_corrupt_boot_and_restore_rejected_before_usb(self):
        for name in ('boot','rest'):
            s,m=self.transport()
            b=bytearray(getattr(m,name)); b[-1]^=1
            setattr(m,name,bytes(b))
            with self.assertRaises(ValueError): m.flash('boot' if name=='boot' else 'restore')
            self.assertEqual(s.link.writes,[])
    def test_restore_packet_boundaries_and_finalization(self):
        s,m=self.transport();m.flash('restore')
        packets=[b for b in s.link.writes if b!=b'\x06']
        for p in packets:
            self.assertEqual(p[0],0x89)
            self.assertEqual(len(p),struct.unpack_from('<H',p,2)[0]+5)
            self.assertEqual(p[-1],checksum(p[:-1]))
        headers=[struct.unpack('<II',p[4:-1]) for p in packets if p[1]==0x10]
        self.assertEqual(headers,[(0x44140000+i*65536,65536) for i in range(4)])
        self.assertEqual(packets[-1][1],0x11)
        self.assertEqual(s.acks,4+128)
        self.assertFalse(s.report['boot_restore_required'])
    def test_boot_does_not_finalize_partial_babe(self):
        s,m=self.transport();m.flash('boot')
        self.assertNotIn(0x12,s.replies)
        self.assertTrue(s.report['boot_restore_required'])
    def test_arbitrary_image_or_loader_refused(self):
        s,m=self.transport()
        with self.assertRaises(ValueError):m.flash('gdfs')
        m.kind='fs'
        with self.assertRaises(ValueError):m.flash('boot')
        self.assertEqual(s.link.writes,[])

if __name__=='__main__': unittest.main()
