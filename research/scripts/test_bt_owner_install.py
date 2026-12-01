"""Offline v3 -> v4 sector boundaries, rollback and drift rejection."""
import struct
import unittest
from unittest.mock import patch
import se_bt_owner_loader as install
from verify_main import blocks

class InstallTests(unittest.TestCase):
    def test_pinned_sectors_and_rollback(self):
        for base in install.PINS:
            old=install.baseline(base);new=install.candidate(base,old)
            address,size={0x45640000:(install.BASE,install.CODE_BYTES),
                0x44540000:(install.MENU_TABLE,8),0x443c0000:(install.TABLE,12)}[base]
            at=address-base
            self.assertEqual(len(new),install.SECTOR)
            self.assertEqual(old[:at],new[:at])
            self.assertEqual(old[at+size:],new[at+size:])
            self.assertEqual(new,(install.OUT/f'sector-{base:08x}.bin').read_bytes())
            for data in (old,new):
                pieces=blocks(install.babe(base,data))
                self.assertEqual(b''.join(d for _,d,_ in pieces),data)
                self.assertEqual([a for a,_,_ in pieces],[base+i*65536 for i in range(4)])

    def test_baseline_drift_rejected(self):
        for base in install.PINS:
            old=bytearray(install.baseline(base));old[0]^=1
            with self.assertRaises(ValueError):install.candidate(base,bytes(old))
        with self.assertRaises(ValueError):install.candidate(0x44000000,b'')

    def test_binary_and_sector_pins_reject_drift(self):
        old=install.baseline(install.BASE & ~(install.SECTOR-1))
        with patch.object(install,'CODE_SHA','0'*64):
            with self.assertRaises(ValueError):install.candidate(0x45640000,old)
        with patch.dict(install.SECTOR_PINS,{0x45640000:'0'*64}):
            with self.assertRaises(ValueError):install.candidate(0x45640000,old)

    def test_hooks_match_linked_symbols(self):
        import json
        symbols=json.loads((install.OUT/'plan.json').read_text())['symbols']
        menu=install.candidate(0x44540000,install.baseline(0x44540000))
        at=install.MENU_TABLE-0x44540000
        self.assertEqual(menu[at:at+8],struct.pack('<II',symbols['conversation_menu_id'],install.BASE|1))

if __name__=='__main__':unittest.main(verbosity=2)
