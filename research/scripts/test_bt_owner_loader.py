"""Resident v4 integration: real RAM upload, MMI and separately scheduled OSE worker.

Hardware/OSE scheduler are mocked. Candidate binaries and reports are isolated.
"""
import json
import struct
import unittest
from unittest.mock import patch
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
import emulate_ram_loader as emu
import test_bt_owner as worker
from test_bt_native import NativeMachine
from build_bt_owner_loader import build,OUT,BASE,TABLE,sha,ROOT
from test_ram_loader_host import Adapter
from ram_loader_host import RamPhone
from ram_voice_host import VoicePhone

class CandidateMachine(worker.WorkerMachine,emu.Machine):
    def __init__(self):
        emu.Machine.__init__(self)
        self.names={k:v-worker.CODE for k,v in emu.names.items()}
        self.u.mem_map(0x300000,0x4000);self.u.mem_map(0x310000,0x10000)
        self.u.mem_map(0x4c0ba000,0x1000);self.u.mem_write(0x4c0ba03c,emu.P(worker.PID))
        self.queue=[];self.sources={};self.context=None;self.in_worker=False
        self.create_count=0;self.create_fail=False;self.blocked=False;self.entry=None
        self.ose_calls=[];self.trace=[];self.sent=[];self.allocations={};self.next=0x310000
    def hook(self,u,address,size,_):
        ose=(0x4418fcdc,0x4418fcf8,0x4418fce8,0x4418fd38,0x4418fd08,0x4418fdf0,0x4418fdd4,0x4418fff4)
        if address in ose and not self.in_at:return worker.WorkerMachine.hook(self,u,address,size,_)
        if (0x44c06398<=address<0x44c065d8 or 0x44c077e0<=address<0x44c078c4 or
            0x44c4751c<=address<0x44c4752c or address in (0x44c9db54,0x44c9db5c,0x44ca3be0)):
            assert self.in_worker,'Native Bluetooth request from MMI/AT'
            return NativeMachine.hook(self,u,address,size,_)
        r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        if address==0x4414a068:
            assert r[0] in (28,29) and r[1]==123
            assert emu.string(u,r[2])=='codex_ram_host_v4'
            if r[0]==29:
                assert not self.in_at;self.env=r[3];result=1
            else:result=self.env
        elif self.api.get(address)=='ALLOC':
            assert not self.in_at and r[1:3]==[1,5] and r[0] in (76,53788),r
            self.calls.append('ALLOC');result=emu.APP if r[0]==76 else self.shared_address
        else:return emu.Machine.hook(self,u,address,size,_)
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    call=emu.Machine.call
    run=emu.Machine.run
    def owner_snapshot(self):
        owner=self.shared_address+53696
        assert self.call('bt_owner_snapshot',owner,0x10c000)==0
        return struct.unpack('<8I',self.u.mem_read(0x10c000,32))

class LoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.names=cls.plan['symbols']
        if 'service' not in cls.names:cls.names['service']=next(v for k,v in cls.names.items() if k.startswith('service.constprop.'))
        image=bytearray(emu.main);code=(OUT/'RamLoader.bin').read_bytes()
        image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(image)))
        image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
        image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=bytes.fromhex(cls.plan['table_new'])
        cls.image=image
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.names))
        self.enterContext(patch.object(emu,'patched',self.image))
        self.enterContext(patch.object(worker,'MMI',111))
        self.enterContext(patch('ram_loader_host.time.sleep',lambda _:None))
        self.m=m=CandidateMachine();m.start()
        self.p=p=RamPhone(Adapter(m));p.identify()
    def probe(self):
        self.p.upload(1,(OUT/'probe.ram').read_bytes());self.p.request(5,1)
        self.m.pump()
        for _ in range(10):self.m.tick()
        self.assertEqual(self.m.visible[-1],'BT worker ready')
        self.assertFalse(self.m.sent)
    def native_probe(self):
        self.probe();self.p.request(8,1,1,256,*([0]*31));self.m.pump()
        self.assertEqual(self.m.owner_snapshot()[0],1)
    def test_ping_then_native_register_remove(self):
        self.native_probe();self.m.reply(tag=0x43440002);self.m.reply(0x3ec9,tag=0x43440002)
        for _ in range(10):self.m.tick()
        self.assertEqual(self.m.visible[-1],'BT worker probe OK')
        self.assertEqual(self.m.owner_snapshot()[6],0)
        self.m.close()
    def test_forced_close_does_not_destroy_pending_worker(self):
        self.native_probe();self.m.call('on_close',emu.APP)
        self.assertFalse(self.m.timers);self.assertFalse(self.m.texts)
        self.m.pump();self.m.reply(tag=0x43440002);self.m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(self.m.owner_snapshot()[6],0)
        self.assertFalse(self.m.allocations)
    def test_ram_module_can_be_replaced_while_resident_worker_drains(self):
        self.native_probe();self.p.stop(1)
        self.p.upload(1,(emu.OUT/'hello-v2.ram').read_bytes());self.p.request(5,1)
        self.assertEqual(self.m.visible[-1],'Hello from RAM v2')
        self.m.pump();self.m.reply(tag=0x43440002);self.m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(self.m.owner_snapshot()[6],0)
        self.m.close()
    def test_existing_voice_capture_reply_playback_and_stop(self):
        m=self.m;p=self.p
        p.upload(1,(emu.OUT/'voice.ram').read_bytes());p.request(5,1)
        voice=VoicePhone(p,1)
        m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ac,16));m.call('acquired_event',emu.SCRATCH,emu.APP)
        for _ in range(320):m.tick()
        raw=b'#!AMR\n'+(b'\x3c'+bytes(range(31)))*400
        m.files['/usb/audio/codex-usb-input.amr']=raw;m.pending=False
        m.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ab,3));m.call('stopped_event',emu.SCRATCH,emu.APP)
        for _ in range(40):m.tick()
        state=voice.state();download,_=voice.download(state);self.assertEqual(download,raw)
        voice.upload(state,bytes(range(256))*3,1000);m.tick();self.assertTrue(m.playing)
        for _ in range(70):m.tick()
        self.assertFalse(m.playing)
        m.call('acquired_event',emu.SCRATCH,emu.APP);p.request(6,1)
        m.pending=False;m.call('stopped_event',emu.SCRATCH,emu.APP)
        self.assertFalse(m.rec);self.assertFalse(m.session);m.close()
        self.assertEqual(m.create_count,0)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(LoaderTests))
    (OUT/'integration.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        code_sha256=sha((OUT/'RamLoader.bin').read_bytes()),hardware_verified=False,
        actual_RAM_upload_and_MAIN_parser=True,scheduler_mocked=True),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
