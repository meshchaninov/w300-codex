import unittest
from se_earpiece import baseline, patched, changes, ALLOWED, SECTOR
from se_native import babe
from verify_main import blocks

class EarpieceTests(unittest.TestCase):
    def test_preserves_hello_and_all_neighbors(self):
        for base in ALLOWED:
            old = baseline(base);new = patched(base, old)
            allowed = {a-base+i for a,o,n in changes() if base <= a < base+SECTOR for i in range(len(o))}
            changed = {i for i,(a,b) in enumerate(zip(old,new)) if a != b}
            self.assertTrue(changed);self.assertLessEqual(changed, allowed)
            self.assertEqual(b''.join(d for a,d,r in blocks(babe(base,new))),new)
        self.assertEqual(patched(0x45640000,baseline(0x45640000))[0x3c000:0x3c08c],baseline(0x45640000)[0x3c000:0x3c08c])
    def test_refuses_changed_neighbor_and_double_install(self):
        for base in ALLOWED:
            old = baseline(base);bad = bytearray(old);bad[0] ^= 1
            with self.assertRaises(ValueError):patched(base,bytes(bad))
            with self.assertRaises(ValueError):patched(base,patched(base,old))

if __name__ == '__main__':unittest.main()
