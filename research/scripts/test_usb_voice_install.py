import unittest
from se_usb_voice import *
class InstallTests(unittest.TestCase):
    def test_all_three_pinned_candidates_and_rollback_images(self):
        preflight()
        for base in ALLOWED:
            old=baseline(base);new=candidate(base,old)
            self.assertEqual(len(new),SECTOR)
            intervals={0x45640000:(BASE-base,CODE_BYTES),0x44540000:(MENU_TABLE-base,8),0x443c0000:(TABLE-base,12)}
            start,size=intervals[base]
            self.assertEqual(old[:start],new[:start]);self.assertEqual(old[start+size:],new[start+size:])
            for data in (old,new):
                pieces=blocks(babe(base,data));self.assertEqual(b''.join(d for _,d,_ in pieces),data)
                self.assertEqual([a for a,_,_ in pieces],[base+i*65536 for i in range(4)])
    def test_full_baseline_drift_rejected(self):
        for base in ALLOWED:
            changed=bytearray(baseline(base));changed[0]^=1
            with self.assertRaises(ValueError):candidate(base,bytes(changed))
    def test_menu_only_renames_existing_item(self):
        old=(ROOT/'releases/usb-voice-v1/build/usb-voice/menu.usb-voice.ml').read_bytes()
        self.assertEqual(old,(OUT/'menu.usb-voice.ml').read_bytes())
if __name__=='__main__':unittest.main()
