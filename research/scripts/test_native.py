"""Consequential patch guards and complete erase-sector transport checks."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from se_native import NativeInstaller, patched_sector, expected_changes, babe, ALLOWED, SECTOR
from se_gdfs import checksum
from se_mod import ModTransport
from verify_main import blocks

class NativeTests(unittest.TestCase):
    def sector(self,base):
        data=bytearray(b'\x91'*SECTOR)
        for addr,old,new in expected_changes():
            if base<=addr<base+SECTOR:data[addr-base:addr-base+len(old)]=old
        return bytes(data)
    def test_preserves_every_other_byte_and_complete_erase_sector(self):
        for base in ALLOWED:
            old=self.sector(base);new=patched_sector(base,old)
            changed={i for i,(a,b) in enumerate(zip(old,new)) if a!=b}
            allowed={a-base+i for a,o,n in expected_changes() if base<=a<base+SECTOR for i in range(len(o))}
            self.assertTrue(changed);self.assertLessEqual(changed,allowed)
            records=blocks(babe(base,new))
            self.assertEqual([a for a,_,_ in records],[base+i*65536 for i in range(4)])
            self.assertEqual(b''.join(d for _,d,_ in records),new)
    def test_rejects_mismatched_bytes_and_out_of_range_images(self):
        for base in ALLOWED:
            bad=bytearray(self.sector(base))
            addr=next(a for a,o,n in expected_changes() if base<=a<base+SECTOR)
            bad[addr-base]^=1
            with self.assertRaises(ValueError):patched_sector(base,bad)
        with self.assertRaises(ValueError):babe(0x44140000,bytes(SECTOR))
        with self.assertRaises(ValueError):babe(ALLOWED[0],bytes(65536))
    def test_packet_boundaries_and_unreviewed_write_rejection(self):
        writes=[]
        with tempfile.TemporaryDirectory() as temp:
            s=SimpleNamespace(directory=Path(temp),report={'boot_restore_required':False},
                              chunks=writes.append,expect=lambda x:None,
                              recv=lambda *a,**k:b'\0',event=lambda x:None,
                              save=lambda name,data:(Path(temp)/name).write_bytes(data))
            t=object.__new__(ModTransport);t.s=s;t.link=SimpleNamespace(write=writes.append);t.kind='flash'
            n=NativeInstaller(t);base=ALLOWED[0];old=self.sector(base)
            s.save('native-original-%08x.bin'%base,old);n.original[base]=old
            with self.assertRaises(ValueError):n.write_sector(base,bytes(SECTOR))
            self.assertEqual(writes,[])
            with self.assertRaises(ValueError):n.read(0x44000000,65536)
            self.assertEqual(writes,[])
            new=patched_sector(base,old);n.read_sector=lambda _:new
            n.write_sector(base,new)
            packets=[p for p in writes if p!=b'\x06']
            for p in packets:
                self.assertEqual(p[-1],checksum(p[:-1]))
            self.assertEqual([p[1] for p in packets].count(0x10),4)
            self.assertEqual([p[1] for p in packets].count(1),128)
            self.assertEqual(packets[0][1],0x0e)
            self.assertEqual(packets[-1][1],0x11)

if __name__=='__main__':unittest.main()
