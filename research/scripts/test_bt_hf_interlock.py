"""Resident HFP ARM worker + stock wrappers, modeled OSE and provider states.

Actual RFCOMM/HFP negotiation and incoming SCO event paths reuse the frozen
worker harness. DSP restoration evidence is injected, not hardware-tested.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_bt_hf_interlock import build,OUT
from build_ram_loader import sha
from test_bt_hf_capsule import Machine as BaseMachine,Tests as Helpers,HEAP
from test_bt_native import CODE,DATA,P
from test_bt_owner import MMI,WORKER
from test_audio_close_barrier import build as build_status
OWNER=HEAP+16;RESIDENT=HEAP+0x1000;DSP=HEAP+0x8000;ROUTE=HEAP+0x9000

class Machine(BaseMachine):
    def __init__(self,blob,names,offsets):
        super().__init__(blob,dict(names),dict(names));self.offsets=offsets;self.timeouts=0
        _,_,size,_,count,_,_,_=struct.unpack_from('<8I',blob)
        image=bytearray(blob[32:32+size])
        for i in range(count):
            off=struct.unpack_from('<I',blob,32+size+i*4)[0]
            struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+RESIDENT)
        self.u.mem_write(RESIDENT,bytes(image));self.u.mem_write(HEAP+12,P(RESIDENT))
        self.names={k:v+RESIDENT-CODE for k,v in names.items()}
        self.code=RESIDENT;self.u.mem_write(0x4c04a748,P(0x448fc949))
    def hook(self,u,address,size,data):
        if address==0x44ca5df8 and u.reg_read(UC_ARM_REG_R0)==100:
            assert self.in_worker
            if self.queue:result=self.queue.pop(0)
            elif self.timeouts:self.timeouts-=1;result=0
            else:self.blocked=True;u.emu_stop();return
            u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        return super().hook(u,address,size,data)
    def command(self,command):
        if command in (1,13):return self.call('bt_hf_owner_probe',OWNER,int(command==1))
        if command==2:self.call('bt_hf_owner_cancel',OWNER);return 0
        if command in (14,15):return self.call('bt_hf_owner_audio',OWNER,int(command==15))
        if command in (3,4):return self.call('bt_hf_owner_sco',OWNER,int(command==4))
        if command==8:self.u.mem_write(OWNER+self.offsets['guard']+120,P(1));return 0
        raise ValueError(command)
    def tick(self,n=1):self.timeouts=n;self.pump()

class Tests(unittest.TestCase):
    listen=Helpers.listen;native=Helpers.native;connection=Helpers.connection
    reply=Helpers.reply;last_command=Helpers.last_command;guard_fixture=Helpers.guard_fixture
    gate_fixture=Helpers.gate_fixture;open_audio_fixture=Helpers.open_audio_fixture
    audio_reply=Helpers.audio_reply
    @classmethod
    def setUpClass(cls):
        cls.blob,cls.names,cls.offsets=build()
        cls.worker_names=cls.names
        _,_,cls.provider_offsets=build_status()
    def setUp(self):
        self.m=Machine(self.blob,self.names,self.offsets);self.bind=True
        for name,value in {'phase':1,'controller_pid':MMI,'audio.pid':0xabc,
                           'audio.bluetooth_pid':0xbbb}.items():self.provider('dsp',name,value)
        for name,value in {'pid':0xabd,'controller_pid':MMI,'auc_pid':0xbbb}.items():self.provider('route',name,value)
    def provider(self,kind,name,value):
        self.m.u.mem_write((DSP if kind=='dsp' else ROUTE)+self.provider_offsets[kind][name],P(value))
    def owner(self,name,value=None):
        addr=OWNER+self.offsets[name]
        if value is not None:self.m.u.mem_write(addr,P(value))
        return self.m.word(addr)
    def launch(self):
        m=self.m;m.call('bt_sco_guard_prepare',OWNER+self.offsets['guard'])
        self.assertEqual(m.command(13),0);m.pump()
        self.assertEqual(m.state()[6],0)
        if self.bind:self.assertEqual(m.call('bt_hf_owner_bind_audio',OWNER,DSP,ROUTE),0)
    def restore_dsp(self):
        for name,value in {'phase':5,'lease.phase':4,'lease.owner':DSP,'audio.monitor_dirty':0,
                'audio.active':0,'audio.busy':0,'audio.monitor_writes':149,'audio.port.sends':12,
                'audio.pause_used':1,'audio.sampled':1,'audio.auc_calls':1,'audio.callback_pid':0xbbb}.items():self.provider('dsp',name,value)
        self.m.u.mem_write(DSP+self.provider_offsets['dsp']['audio.sample'],
                          struct.pack('<8I',0,12,0x68b5b0d8,3,0x10001,0x10001,1203,(12<<16)|149))
    def running(self,late=False):
        self.open_audio_fixture()
        if not late:self.audio_reply()
        self.provider('dsp','phase',3);self.provider('dsp','audio.monitor_dirty',1)
        for name,value in {'phase':2,'busy':1,'held':1,'touched':5}.items():self.provider('route',name,value)
    def release_pcm(self):
        for name,value in {'phase':4,'cancel':1,'touched':4}.items():self.provider('route',name,value)
        self.m.u.mem_write(ROUTE+self.provider_offsets['route']['backup']+16,P(1))
        self.m.u.mem_write(ROUTE+self.provider_offsets['route']['expected']+16,P(1))
        self.m.u.mem_write(0x4c0489e9+196,b'\x04')
    def count(self,id):return sum(s[:4]==P(id) for s in self.m.sent)
    def test_binding_is_controller_owned_once_and_before_service(self):
        self.launch();self.assertEqual(self.owner('bridge_bound'),1)
        self.assertEqual(self.m.call('bt_hf_owner_bind_audio',OWNER,DSP,ROUTE),-1)
        self.assertEqual(self.owner('bridge_close_requested'),0)
        self.m.u.mem_write(CODE,bytes(65536))
        self.assertEqual(self.owner('bridge'),OWNER+self.offsets['audio'])
    def test_foreign_or_active_provider_cannot_bind(self):
        for kind,name,value in [('dsp','controller_pid',MMI+1),('dsp','phase',3),
             ('dsp','pending',1),('route','held',1),('route','auc_pid',0xccc)]:
            self.setUp();self.bind=False;self.launch();self.provider(kind,name,value)
            self.assertEqual(self.m.call('bt_hf_owner_bind_audio',OWNER,DSP,ROUTE),-1)
            self.assertEqual(self.owner('bridge_bound'),0)
    def test_idle_negotiation_does_not_request_early_DSP_stop(self):
        self.gate_fixture();self.assertEqual(self.owner('bridge_close_requested'),0)
    def test_local_cancel_waits_for_DSP_and_PCM_then_AUC_ACK_before_SCO(self):
        self.running();m=self.m;m.command(2);m.pump()
        self.assertEqual(self.owner('bridge_close_requested'),1)
        self.assertEqual(self.count(0x3c59),0);self.assertEqual(self.count(0x3df4),0)
        self.restore_dsp();m.tick();self.assertEqual(self.count(0x3c59),0)
        self.release_pcm();m.tick();self.assertEqual(self.count(0x3c59),1)
        self.assertEqual(self.count(0x3df4),0)
        self.audio_reply(0x3c90);self.assertEqual(self.count(0x3df4),1)
        m.tick(3);self.assertEqual(self.count(0x3c59),1);self.assertEqual(self.count(0x3df4),1)
    def test_remote_SCO_loss_keeps_AUC_alive_until_cleanup(self):
        self.running();m=self.m
        self.native((P(0x3e96)+P(0x60000001)+b'abcdef'+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
        self.assertEqual(self.owner('bridge_close_requested'),1)
        self.assertEqual(self.count(0x3c59),0)
        self.restore_dsp();self.release_pcm();m.tick();self.assertEqual(self.count(0x3c59),1)
        self.audio_reply(0x3c90);self.assertEqual(self.owner('audio'),0)
    def test_late_open_cancel_does_not_bypass_barrier_after_GUI_erasure(self):
        self.running(late=True);m=self.m;m.command(2);m.pump()
        m.u.mem_write(CODE,bytes(65536));self.audio_reply()
        self.assertEqual(self.owner('audio'),2);self.assertEqual(self.count(0x3c59),0)
        self.restore_dsp();self.release_pcm();m.tick();self.assertEqual(self.count(0x3c59),1)
        self.audio_reply(0x3c90);self.assertEqual(self.owner('audio'),0)
    def test_pinned_DSP_does_not_close_or_repeat_commands_on_timer(self):
        self.running();self.m.command(15);self.m.pump()
        self.provider('dsp','phase',6);self.m.tick(50)
        self.assertEqual(self.count(0x3c59),0);self.assertEqual(self.count(0x3df4),0)
    def test_close_error_does_not_drop_SCO_or_repeat_close(self):
        self.running();self.m.command(2);self.m.pump()
        self.restore_dsp();self.release_pcm();self.m.tick();self.audio_reply(0x3c90,status=6)
        self.m.tick(5);self.assertEqual(self.owner('audio'),4)
        self.assertEqual(self.count(0x3c59),1);self.assertEqual(self.count(0x3df4),0)
    def test_explicit_SCO_stop_uses_same_barrier(self):
        self.running();self.m.command(4);self.m.pump()
        self.assertEqual(self.owner('bridge_sco_stop'),1)
        self.assertEqual(self.count(0x3df4),0)
        self.restore_dsp();self.release_pcm();self.m.tick();self.audio_reply(0x3c90)
        self.assertEqual(self.count(0x3df4),1)
    def test_no_new_audio_start_after_close_intent(self):
        self.running();self.m.command(15);self.m.pump()
        self.restore_dsp();self.release_pcm();self.m.tick();self.audio_reply(0x3c90)
        n=self.count(0x3c58);self.m.command(14);self.m.pump()
        self.assertEqual(self.count(0x3c58),n)
    def test_complete_cancel_releases_service_after_native_close_evidence(self):
        self.running();m=self.m;m.command(2);m.pump()
        self.restore_dsp();self.release_pcm();m.tick();self.audio_reply(0x3c90)
        self.native(P(0x3e95)+P(0x60000001)+bytes(4))
        self.assertEqual(m.state()[6],1)
        self.native((P(0x3e96)+P(0x60000001)+b'abcdef'+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
        self.assertEqual(self.count(0x3df3),1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
        self.assertEqual(m.state()[6],1)
        self.connection(1);m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertEqual(m.state()[9],0);self.assertEqual(m.state()[24],0)
        self.assertEqual(self.owner('audio'),0);self.assertFalse(m.allocations)
    def test_route_admission_refusal_can_close_without_DSP_start(self):
        self.open_audio_fixture();self.audio_reply()
        self.provider('route','error',1)
        self.m.command(2);self.m.pump()
        self.assertEqual(self.count(0x3c59),0)
        # Coordinator cancels the never-started DSP session; no mutation.
        self.provider('dsp','phase',5);self.m.tick()
        self.assertEqual(self.count(0x3c59),1)
        self.audio_reply(0x3c90);self.assertEqual(self.count(0x3df4),1)

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
        hardware_executed=False,coordinator_integrated=False,OSE_and_provider_states_modeled=True,
        native_HFP_worker_and_AUC_wrappers_executed=True,worker_sha256=sha(Tests.blob)),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())
