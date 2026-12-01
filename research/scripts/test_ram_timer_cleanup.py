"""Regression against installed v3 and an isolated proposed resident fix.

Produces no flash sectors or installation package. Does not change build/ram-loader.
"""
import json
import struct
import unittest
from unittest.mock import patch
import emulate_ram_loader as emu
from build_ram_loader import ROOT,BASE,TABLE,FLAGS,run,symbols,package,sha
from ram_loader_host import RamPhone
from test_ram_loader_host import Adapter

OUT=ROOT/'build/ram-cleanup-candidate'

def prepare():
    OUT.mkdir(exist_ok=True)
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/loader.c'),'-o',str(OUT/'loader.o'))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(OUT/'cpu.o'))
    elf=OUT/'RamLoader.elf'
    run('arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/ram/loader.ld'),'-o',str(elf),str(OUT/'loader.o'),str(OUT/'cpu.o'))
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(OUT/'RamLoader.bin'))
    names=symbols(elf)
    if 'service' not in names:names['service']=next(v for k,v in names.items() if k.startswith('service.constprop.'))
    code=(OUT/'RamLoader.bin').read_bytes()
    image=bytearray(emu.main);image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(image)))
    image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
    image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=struct.pack('<III',names['codex_at_name'],names['codex_at_entry']|1,0)
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/tests/ram_cleanup_fixture.c'),'-o',str(OUT/'fixture.o'))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(OUT/'fixture.elf'),str(OUT/'fixture.o'))
    fixture,_=package(OUT/'fixture.elf',104,4)
    return names,image,fixture

class CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.names,cls.image,cls.fixture=prepare()
    def setUp(self):
        self.sleep=patch('ram_loader_host.time.sleep',lambda _:None);self.sleep.start();self.addCleanup(self.sleep.stop)
    def start(self):
        m=emu.Machine();m.start();p=RamPhone(Adapter(m));p.identify();p.upload(1,self.fixture);p.request(5,1)
        return m,p
    def candidate(self):
        self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
    def test_original_v3_reproduces_pending_stop(self):
        m,p=self.start();self.assertEqual(p.request(6,1),3)
        m.tick();m.tick();self.assertEqual(p.state()['mode'],3)
    def test_candidate_finishes_timer_cleanup_before_next_upload(self):
        self.candidate();m,p=self.start();self.assertEqual(p.request(6,1),3)
        m.tick();self.assertEqual(p.state()['mode'],1)
        p.upload(1,(emu.OUT/'hello-v1.ram').read_bytes());p.request(5,1)
        self.assertEqual(m.visible[-1],'Hello from RAM v1');m.close()
    def test_back_waits_for_cleanup_then_closes(self):
        self.candidate();m,p=self.start();before=m.calls.count('CLOSE_BOOK')
        m.call('end_key',emu.APP,emu.GUI)
        self.assertEqual(m.calls.count('CLOSE_BOOK'),before)
        m.tick();self.assertEqual(m.calls.count('CLOSE_BOOK'),before)
        m.tick();self.assertEqual(m.calls.count('CLOSE_BOOK'),before+1)
        m.call('on_close',emu.APP);self.assertFalse(m.timers);self.assertFalse(m.texts)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CleanupTests))
    (OUT/'verification.json').write_text(json.dumps(dict(
        passed=result.wasSuccessful(),tests=result.testsRun,
        candidate_sha256=sha((OUT/'RamLoader.bin').read_bytes()),
        installed=False,flash_package_generated=False,
        scope='Timer-based STOP completion only; not Bluetooth/OSE worker lifecycle validation'
    ),indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
