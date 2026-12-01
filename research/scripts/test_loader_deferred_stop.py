"""Frozen installed resident v4 retains RAM banks until asynchronous STOP ends."""
import json,unittest
from unittest.mock import patch
from pathlib import Path
import emulate_ram_loader as emu
from build_ram_loader import ROOT,FLAGS,run,package,sha
from test_bt_owner_loader import CandidateMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone,ResidentError
import test_bt_owner as worker
OUT=ROOT/'build/loader-deferred-stop-test'
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        frozen=ROOT/'build/bt-owner-loader-v4';p=json.loads((frozen/'plan.json').read_text())
        code=(frozen/'RamLoader.bin').read_bytes()
        assert sha(code)==p['code_sha256']=='6e62d8d780ebb86a3f680802e6a5f7dfdcc6105e3f9916a1ba9f5a86661079ee'
        cls.names=dict(p['symbols'])
        if 'service' not in cls.names:cls.names['service']=next(v for k,v in cls.names.items() if k.startswith('service.constprop.'))
        image=bytearray(emu.main);image.extend(b'\xff'*max(0,emu.BASE+len(code)-emu.MAIN_BASE-len(image)))
        image[emu.BASE-emu.MAIN_BASE:emu.BASE-emu.MAIN_BASE+len(code)]=code
        image[emu.TABLE-emu.MAIN_BASE:emu.TABLE-emu.MAIN_BASE+12]=bytes.fromhex(p['table_new']);cls.image=image
        OUT.mkdir(exist_ok=True);src=OUT/'deferred.c';obj=OUT/'deferred.o';elf=OUT/'deferred.elf'
        src.write_text('#include "api.h"\nint module_entry(const RamApi*a,void*state,u32 e,void*d){(void)d;u32*s=state;if(e==RAM_START){*s=0;return 0;}if(e==RAM_STOP){*s=3;a->timer(a->context,200);return 1;}if(e==RAM_TICK && *s){(*s)--;a->timer(a->context,200);return *s?1:0;}return *s?1:0;}\n')
        run('arm-none-eabi-gcc',*FLAGS,'-I',str(ROOT/'native/ram'),'-c',str(src),'-o',str(obj))
        run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
        cls.blob=package(elf,999,4)[0]
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
        self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
        self.m=CandidateMachine();self.m.start();self.p=RamPhone(Adapter(self.m));self.p.identify()
        self.p.upload(1,self.blob);self.p.request(5,1)
    def test_Back_retains_Book_until_timer_cleanup_finishes(self):
        m=self.m;before=m.calls.count('CLOSE_BOOK');m.call('end_key',emu.APP,emu.GUI)
        self.assertEqual(self.p.state()['mode'],3);self.assertEqual(m.calls.count('CLOSE_BOOK'),before)
        for _ in range(8):m.tick()
        self.assertEqual(m.calls.count('CLOSE_BOOK'),before)
        for _ in range(24):
            if m.calls.count("CLOSE_BOOK")!=before:break
            m.tick()
        self.assertEqual(m.calls.count('CLOSE_BOOK'),before+1)
    def test_host_STOP_rejects_upload_until_cleanup_finishes(self):
        self.assertEqual(self.p.request(6,1),3)
        self.assertIsNone(self.m.at("2,1,32,0,0",valid=False))
        for _ in range(40):self.m.tick()
        s=self.p.state();self.assertEqual(s['mode'],1);self.assertEqual(s['open'],1)
    def test_audio_event_nonzero_cannot_release_stopping_bank(self):
        self.p.request(6,1);self.m.call('stopped_event',0,emu.APP)
        self.assertEqual(self.p.state()['mode'],3)
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    if OUT.exists():(OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,real_installed_resident=True,module_is_synthetic=True),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
