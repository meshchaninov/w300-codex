"""Execute the compiled inventory on MAIN, with a synthetic read-only BT table."""
import unittest
from unittest.mock import patch
from unicorn import UC_PROT_READ
from emulate_ram_loader import Machine,OUT,P
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from bluetooth_inventory import snapshot

class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.sleep=patch('ram_loader_host.time.sleep',lambda _:None);self.sleep.start()
        self.m=Machine();self.m.u.mem_map(0x4c022000,4096)
        self.m.u.mem_map(0x4c100000,4096)
        self.m.start();self.p=RamPhone(Adapter(self.m));self.p.identify()
        self.p.upload(1,(OUT/'bluetooth-inventory.ram').read_bytes());self.p.request(5,1)
    def tearDown(self):self.sleep.stop()
    def root(self,pointer):self.m.u.mem_write(0x4c022ef0,P(pointer))
    def test_inventory_reads_only_projected_fields(self):
        self.root(0x4c100000)
        for slot,service in ((0,0),(1,5),(29,35)):
            record=0x4c100000+36+48*slot
            self.m.u.mem_write(record,b'\x02');self.m.u.mem_write(record+12,bytes([service]));self.m.u.mem_write(record+44,b'\x01')
        self.m.u.mem_protect(0x4c022000,4096,UC_PROT_READ)
        self.m.u.mem_protect(0x4c100000,4096,UC_PROT_READ)
        slots=snapshot(self.p,1)
        self.assertEqual([s['name'] for s in slots],['DUN','HandsFreeAG','HID'])
        self.p.stop(1);self.m.close()
        self.assertFalse(self.m.files);self.assertFalse(self.m.rec);self.assertFalse(self.m.playing)
    def test_uninitialized_table(self):
        self.root(0)
        with self.assertRaisesRegex(ValueError,'not initialized'):snapshot(self.p,1)
    def test_exact_observed_live_root(self):
        self.m.u.mem_map(0x4c802000,4096);self.root(0x4c802438)
        self.m.u.mem_protect(0x4c802000,4096,UC_PROT_READ)
        self.assertEqual(snapshot(self.p,1),[])
    def test_invalid_address_rejected_before_dereference(self):
        for pointer in (0x1000,0x4c100001,0x4c800000-100,0x4c80243c,0xffffffff):
            with self.subTest(pointer=pointer):
                self.root(pointer)
                with self.assertRaisesRegex(ValueError,'outside checked'):snapshot(self.p,1)

if __name__=='__main__':unittest.main()
