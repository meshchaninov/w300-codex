"""Real resident v4 + tracing voice ARM module, mocked devices and files."""
import json,struct,unittest
from unittest.mock import patch
from unicorn import UC_HOOK_MEM_WRITE
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_bt_owner_loader import CandidateMachine
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from codec_state_trace_host import TracePhone
from build_codec_state_trace import build,OUT
from build_bt_owner_loader import BASE,TABLE,ROOT,sha

class TraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=build()
        resident=ROOT/'build/bt-owner-loader-v4';plan=json.loads((resident/'plan.json').read_text())
        cls.names=plan['symbols'];cls.names['service']=next(v for k,v in cls.names.items() if k.startswith('service.constprop.'))
        cls.image=bytearray(emu.main);code=(resident/'RamLoader.bin').read_bytes()
        cls.image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(cls.image)))
        cls.image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
        cls.image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=bytes.fromhex(plan['table_new'])
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.names));self.enterContext(patch.object(emu,'patched',self.image))
        self.enterContext(patch.object(worker,'MMI',111));self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
        self.m=m=CandidateMachine();m.u.mem_map(0x4c048000,12288);self.route_writes=[]
        m.u.hook_add(UC_HOOK_MEM_WRITE,lambda u,a,p,s,v,d:self.route_writes.append((p,s)),begin=0x4c048000,end=0x4c04afff)
        m.start();self.p=p=RamPhone(Adapter(m));p.identify();p.upload(1,(OUT/'trace.ram').read_bytes());p.request(5,1)
        self.phone=TracePhone(p,1)
    def acquired(self):
        self.m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ac,16));self.m.call('acquired_event',emu.SCRATCH,emu.APP)
    def stopped(self):
        m=self.m;m.files['/usb/audio/codex-usb-input.amr']=b'#!AMR\n'+(b'\x3c'+bytes(31))*400;m.pending=False
        m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ab,3));m.call('stopped_event',emu.SCRATCH,emu.APP)
    def test_one_voice_turn_trace_then_stop_without_second_recording(self):
        m=self.m;self.acquired();m.u.mem_write(0x4c04966c,bytes([0x11])*32)
        m.u.mem_write(0x4c0489e9,bytes([0x33])*768)
        m.u.mem_write(0x4c048797,bytes([0x44])*64);m.u.mem_write(0x4c04a738,bytes([0x55])*32)
        self.phone.state()
        for _ in range(320):m.tick()
        self.stopped()
        for _ in range(40):m.tick()
        state=self.phone.state();self.assertEqual(state['state'],2)
        self.assertEqual(self.phone.trace(2)['mixer_state_hex'],'11'*32)
        self.assertEqual(self.phone.codec(0),bytes(768))
        self.assertEqual(self.phone.codec(1),bytes([0x33])*768)
        self.assertEqual(self.phone.control(1)['software_state_hex'],'44'*64)
        self.assertEqual(self.phone.control(1)['profile_state_hex'],'55'*32)
        m.u.mem_write(0x4c0495c2,b'\1')
        self.phone.upload(state,bytes(range(256))*3,1000);m.tick()
        self.assertTrue(m.playing);m.u.mem_write(0x4c04966c,bytes([0x22])*32)
        self.assertEqual(self.phone.trace(4)['mixer_state_hex'],'22'*32)
        self.assertEqual(self.phone.codec(2),bytes([0x33])*768)
        m.u.mem_write(0x4c0489e9,bytes([0x66])*768)
        self.assertEqual(self.phone.codec(2),bytes([0x33])*768)
        for _ in range(70):m.tick()
        self.assertEqual(self.phone.state()['state'],0)
        self.assertEqual(self.phone.trace(9)['turn'],1)
        self.assertFalse(m.rec);self.assertFalse(m.session);self.assertFalse(m.playing)
        self.assertEqual(m.volume,25);self.assertFalse(self.route_writes)
        self.p.stop(1);self.p.upload(1,(emu.OUT/'voice.ram').read_bytes())
        self.assertEqual(self.p.state()['tag'],100);m.close()
    def test_back_during_recording_drains_recorder(self):
        self.acquired();self.p.request(6,1);self.assertTrue(self.m.pending)
        self.stopped();self.assertEqual(self.p.state()['mode'],1)
        self.assertFalse(self.m.session);self.assertFalse(self.route_writes);self.m.close()
    def test_trace_index_bounds_and_unseen_phase(self):
        self.assertIsNone(self.phone.trace(4))
        with self.assertRaises(ValueError):self.phone.codec(1)
        with self.assertRaises(RuntimeError):self.phone.codec(3)
        from codec_state_trace_host import rpc
        with self.assertRaises(RuntimeError):rpc(self.p,1,struct.pack('<III',5,0,7))
        with self.assertRaises(RuntimeError):self.phone.trace(10)
        self.assertFalse(self.route_writes)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(TraceTests))
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'sha256':sha((OUT/'trace.ram').read_bytes()),
        'hardware_verified':False,'audio_route_writes':False,'source_sha256':{n:sha((ROOT/n).read_bytes()) for n in
        ('native/ram/codec_state_trace.c','native/ram/voice.c','scripts/codec_state_trace_host.py','scripts/test_codec_state_trace.py')}}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
