import unittest
from se_conversation_probe import preflight,baseline,candidate,BASE,ALLOWED,SECTOR,CODE_BYTES

class InstallTests(unittest.TestCase):
    def test_full_current_baselines_and_narrow_patch(self):
        preflight()
        for base in ALLOWED:
            old=baseline(base);new=candidate(base,old)
            p,n=(BASE-base,CODE_BYTES) if base==0x45640000 else (0x44572164-base,8)
            self.assertEqual(len(new),SECTOR)
            self.assertEqual(old[:p],new[:p]);self.assertEqual(old[p+n:],new[p+n:])
            broken=bytearray(old);broken[0]^=1
            with self.assertRaises(ValueError):candidate(base,bytes(broken))
    def test_other_sectors_rejected(self):
        for base in (0x443c0000,0x44140000,0x45c00000):
            with self.assertRaises(ValueError):baseline(base)

if __name__=='__main__':unittest.main()
