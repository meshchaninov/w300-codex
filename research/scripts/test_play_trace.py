"""Playback trace on real resident ARM code, hardware APIs mocked."""
import json,struct,unittest
from unittest.mock import patch
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_bt_owner_loader import CandidateMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from audio_trace_host import rpc
from play_trace_host import read_status,read_row
from build_play_trace import build,OUT
from build_bt_owner_loader import BASE,TABLE,ROOT,sha

class PlayMachine(CandidateMachine):
    def hook(self,u,address,size,data):
        if address==0x453e0f3c:
            assert not self.in_at
            assert u.reg_read(UC_ARM_REG_R0)==42
            u.mem_write(u.reg_read(UC_ARM_REG_R1),b'\xf7')
            u.mem_write(u.reg_read(UC_ARM_REG_R2),b'\x03')
            u.reg_write(UC_ARM_REG_R0,0 if self.playing else 0xffffffff)
            u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        return super().hook(u,address,size,data)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=build();resident=ROOT/'build/bt-owner-loader-v4'
        plan=json.loads((resident/'plan.json').read_text());cls.names=plan['symbols']
        cls.names['service']=next(v for k,v in cls.names.items() if k.startswith('service.constprop.'))
        cls.image=bytearray(emu.main);code=(resident/'RamLoader.bin').read_bytes()
        cls.image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(cls.image)))
        cls.image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
        cls.image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=bytes.fromhex(plan['table_new'])
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
        self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
        self.m=m=PlayMachine();m.u.mem_map(0x4c049000,8192);self.writes=[]
        m.u.hook_add(UC_HOOK_MEM_WRITE,lambda u,a,p,s,v,d:self.writes.append((p,s)),begin=0x4c049000,end=0x4c04afff)
        m.files[emu.REPLY]=(ROOT/'build/voice/cove-repeat/codex-reply-01.mp3').read_bytes()
        m.start();self.p=p=RamPhone(Adapter(m));p.identify();p.upload(1,(OUT/'trace.ram').read_bytes())
    def assert_clean(self):
        self.assertFalse(self.m.playing);self.assertFalse(self.m.rec);self.assertFalse(self.m.session)
        self.assertFalse(self.writes);self.assertEqual(self.m.volume,25)
        self.assertNotIn('REC_NEW',self.m.calls);self.assertNotIn('FWRITE',self.m.calls)
    def test_fixed_snapshots_survive_audio_completion(self):
        m=self.m;m.u.mem_write(0x4c0494f8,bytes([0x31])*200)
        self.p.request(5,1);self.assertTrue(m.playing)
        for _ in range(500):m.tick()
        self.assertEqual(read_status(self.p,1),(1,8,12000))
        rows=[read_row(self.p,1,i) for i in range(8)]
        self.assertEqual([r['scheduled_ms'] for r in rows],[0,250,500,1000,2000,4000,8000,12000])
        self.assertTrue(all(r['session_gain_db']==-9 for r in rows))
        self.assertEqual(rows[0]['AUC_slots_hex'],'31'*200)
        m.u.mem_write(0x4c0494f8,bytes(200))
        self.assertEqual(read_row(self.p,1,0),rows[0])
        with self.assertRaises(RuntimeError):rpc(self.p,1,struct.pack('<3I',4,8,0))
        with self.assertRaises(RuntimeError):rpc(self.p,1,struct.pack('<3I',4,0,304))
        self.assert_clean();self.p.stop(1);self.p.upload(1,(emu.OUT/'voice.ram').read_bytes())
        self.assertEqual(self.p.state()['tag'],100);m.close()
    def test_back_stops_playback_and_restores_volume(self):
        self.p.request(5,1);self.assertTrue(self.m.playing)
        self.m.close();self.assert_clean()
    def test_wrong_cached_reply_never_starts_audio(self):
        self.m.files[emu.REPLY]=b'wrong reply'
        with self.assertRaises(RuntimeError):self.p.request(5,1)
        self.assertNotIn('PLAY',self.m.calls);self.assert_clean();self.m.close()

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'sha256':sha((OUT/'trace.ram').read_bytes()),
            'hardware_mocked':True,'source_sha256':{n:sha((ROOT/n).read_bytes()) for n in
                ('native/ram/play_trace.c','native/ram/voice.c','scripts/build_play_trace.py',
                 'scripts/play_trace_host.py','scripts/test_play_trace.py','scripts/audio_trace_host.py')}}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
