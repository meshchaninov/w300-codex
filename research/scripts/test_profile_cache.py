"""Run the actual tag188 module through resident v4 with fixed RAM fixtures."""
import json,struct,unittest
from unittest.mock import patch
from unicorn import UC_HOOK_MEM_WRITE
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_bt_owner_loader import CandidateMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from codec_trace_host import rpc
from build_profile_cache import build,OUT
from build_bt_owner_loader import BASE,TABLE,ROOT,sha

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=build();resident=ROOT/'build/bt-owner-loader-v4';plan=json.loads((resident/'plan.json').read_text())
        cls.names=plan['symbols'];cls.names['service']=next(v for k,v in cls.names.items() if k.startswith('service.constprop.'))
        cls.image=bytearray(emu.main);code=(resident/'RamLoader.bin').read_bytes()
        cls.image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(cls.image)))
        cls.image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
        cls.image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=bytes.fromhex(plan['table_new'])
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
        self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
        self.m=m=CandidateMachine();m.u.mem_map(0x4c048000,0xa000)
        self.fixture=bytes((i*17+i//256)&255 for i in range(4590*2))
        m.u.mem_write(0x4c04bbb8,self.fixture)
        self.writes=[];m.u.hook_add(UC_HOOK_MEM_WRITE,lambda u,a,p,s,v,d:self.writes.append((p,s)),begin=0x4c048000,end=0x4c051fff)
        m.start();self.p=p=RamPhone(Adapter(m));p.identify();p.upload(1,(OUT/'module.ram').read_bytes());p.request(5,1)
    def request(self,slot,page):return rpc(self.p,1,struct.pack('<II',slot,page))
    def test_exact_cache_both_slots_no_audio_and_stop(self):
        data=b''.join(self.request(slot,page) for slot in range(2) for page in range(36))
        self.assertEqual(data,self.fixture);self.assertFalse(self.writes)
        self.assertFalse(self.m.rec);self.assertFalse(self.m.playing)
        self.p.stop(1);self.assertEqual(self.p.state()['mode'],1)
        self.p.upload(1,(emu.OUT/'voice.ram').read_bytes());self.assertEqual(self.p.state()['tag'],100)
    def test_bounds_and_active_audio_rejected(self):
        for slot,page in [(2,1),(3,0),(0,36),(0xffffffff,0),(0,0xffffffff)]:
            with self.assertRaises(RuntimeError):self.request(slot,page)
        self.assertEqual(len(self.request(2,0)),32)
        self.m.u.mem_write(0x4c0495c2,b'\1')
        with self.assertRaises(RuntimeError):self.request(0,0)
        self.assertFalse(self.writes)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        sha256=sha((OUT/'module.ram').read_bytes()),hardware_verified=False,
        source_sha256={n:sha((ROOT/n).read_bytes()) for n in ['native/ram/profile_cache.c','scripts/build_profile_cache.py','scripts/test_profile_cache.py']}),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
