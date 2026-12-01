"""Real ARM launcher + HFP worker; asynchronous DSP/route completions mocked.

Prove ordering, no false success on faults, and STOP retention semantics.
No DSP hardware or native codec acknowledgements are simulated as proof of
physical audio. Forced Book destruction is intentionally outside this scope.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_hf_route_mic_speaking import Machine as BaseMachine
from test_bt_hf_route_mic_long import Tests as Helpers,DSP,ROUTE,P
from test_bt_hf_capsule import HEAP,MESSAGE
from build_bt_hf_ordered_stop import build,OUT
from build_ram_loader import ROOT,FLAGS,run,sha

class Machine(BaseMachine):
    def __init__(self,*a,**kw):
        self.route_snapshot=[0]*28;self.route_snapshot_fail=False
        super().__init__(*a,**kw)
    def hook(self,u,address,size,data):
        if address==self.route_code+(self.descriptor['SNAPSHOT']&~1):
            self.pcm_calls.append('SNAPSHOT')
            if not self.route_snapshot_fail:
                u.mem_write(u.reg_read(UC_ARM_REG_R1),struct.pack('<28I',*self.route_snapshot))
            u.reg_write(UC_ARM_REG_R0,0xffffffff if self.route_snapshot_fail else 0)
            u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        super().hook(u,address,size,data)

class Tests(unittest.TestCase):
    machine_type=Machine;build_factory=staticmethod(build);build_dir=OUT
    compile_extra=('-DCODEX_ROUTE_PCM_LINE',)
    launch=Helpers.launch;listen=Helpers.listen;native=Helpers.native
    @classmethod
    def setUpClass(cls):
        Helpers.setUpClass.__func__(cls)
        names=['monitor_dirty','port.uncertain','port.sends','monitor_writes','active','sample']
        src=OUT/'cleanup_offsets.c';obj=OUT/'cleanup_offsets.o';raw=OUT/'cleanup_offsets.bin'
        src.write_text('#include "auc_dispatch_owner.h"\n#include <stddef.h>\nconst unsigned offsets[]={'+','.join('offsetof(AucDispatchOwner,'+n+')' for n in names)+'};\n')
        run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_DSP_PAUSE=10','-I',str(ROOT/'native/ram'),'-c',str(src),'-o',str(obj))
        run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(obj),str(raw))
        cls.dsp_offsets=dict(zip(names,struct.unpack('<6I',raw.read_bytes())))
    def setUp(self):Helpers.setUp(self)
    def fixture(self,listen=False):
        self.listen() if listen else self.launch()
        self.m.install_dsp();self.m.install_pcm()
    def dsp(self,name,value):self.m.u.mem_write(DSP+16+self.dsp_offsets[name],P(value))
    def diag(self):
        self.assertEqual(self.m.command(64),0)
        return struct.unpack('<3I',self.m.u.mem_read(MESSAGE+72,12))
    def tick(self):return self.m.event(2)
    def test_package_reserves_cleanup_state(self):
        self.assertEqual(struct.unpack_from('<I',self.blob,20)[0],140)
    def test_busy_DSP_blocks_route_and_HF_cancellation(self):
        self.fixture(True);m=self.m;m.dsp_busy=True
        self.assertEqual(m.event(3),1)
        for _ in range(4):self.assertEqual(self.tick(),1)
        self.assertEqual(self.diag()[0],1);self.assertEqual(m.dsp_calls.count('CANCEL'),1)
        self.assertNotIn('CANCEL',m.pcm_calls);self.assertEqual(m.word(HEAP+24),0)
    def test_idle_order_finishes_only_after_each_phase(self):
        self.fixture();m=self.m
        self.assertEqual(m.event(3),1);self.assertEqual(self.diag()[0],2)
        self.assertEqual(m.pcm_calls.count('CANCEL'),1)
        self.assertEqual(self.tick(),1);self.assertEqual(self.diag()[0],3)
        self.assertEqual(self.tick(),1);self.assertEqual(self.diag()[0],4)
        self.assertEqual(self.tick(),0);self.assertEqual(self.diag()[0],5)
        self.assertEqual(m.event(3),0)
    def test_route_PCM_ack_precedes_HF_cancel(self):
        self.fixture(True);m=self.m;r=m.route_snapshot
        r[0]=3;r[6]=1;r[8]=1;r[23]=5;r[26]=1;r[27]=0;r[15]=0
        self.assertEqual(m.command(2),0);self.assertEqual(self.tick(),1)
        for _ in range(3):self.tick()
        self.assertEqual(m.word(HEAP+24),0)
        r[0]=4;r[23]=4;r[27]=1;r[15]=0x400
        self.tick();self.assertEqual(m.word(HEAP+24),1);self.assertEqual(self.diag()[0],3)
    def test_PCM_backup_mismatch_blocks_HF_close(self):
        for expected,actual in ((0,1),(1,0)):
            self.setUp();self.fixture(True);m=self.m;r=m.route_snapshot
            r[0]=4;r[6]=1;r[8]=1;r[23]=4;r[26]=1;r[27]=expected;r[15]=actual<<10
            m.command(2);self.tick();self.tick()
            self.assertEqual(m.word(HEAP+24),0);self.assertEqual(self.diag()[0],2)
    def test_dirty_uncertain_or_unverified_DSP_pins_without_close(self):
        for name in ('monitor_dirty','port.uncertain','monitor_writes','port.sends'):
            self.setUp();self.fixture(True);self.dsp(name,1)
            self.assertEqual(self.m.event(3),1)
            self.assertEqual(self.diag()[:2],(6,3))
            self.assertNotIn('CANCEL',self.m.pcm_calls);self.assertEqual(self.m.word(HEAP+24),0)
    def test_verified_DSP_rollback_allows_route_release(self):
        self.fixture();m=self.m;self.dsp('monitor_writes',149);self.dsp('port.sends',12)
        m.u.mem_write(DSP+16+self.dsp_offsets['sample'],struct.pack('<8I',5,12,0x68b5b0d8,3,0x10001,0,1203,786581))
        self.assertEqual(m.event(3),1);self.assertEqual(self.diag()[0],2)
    def test_foreign_audio_events_cannot_finish_pending_stop(self):
        self.fixture();self.m.dsp_busy=True;self.m.event(3)
        for event in (0x37b3,0x37b0,0x37ab,0x37ac,17,0):
            self.assertEqual(self.m.event(event),1)
        self.assertEqual(self.diag()[0],1)
    def test_mutating_commands_rejected_while_stopping(self):
        self.fixture();self.m.dsp_busy=True;self.m.command(2)
        for command in (1,3,4,8,11,13,14,15,18,61,62,63):
            self.assertEqual(self.m.command(command),-1)
        self.assertEqual(self.m.command(0),0);self.assertEqual(self.m.word(MESSAGE+68),128)
    def test_missing_or_changed_worker_identity_pins(self):
        for address in (DSP,ROUTE):
            self.setUp();self.fixture(True);self.m.u.mem_write(address,P(0))
            self.assertEqual(self.m.event(3),1);self.assertEqual(self.diag()[:2],(6,1))
            self.assertEqual(self.m.word(HEAP+24),0)
    def test_snapshot_overlap_waits_without_cancelling_HF(self):
        self.fixture(True);m=self.m;m.route_snapshot_fail=True;m.event(3)
        self.tick();self.assertEqual(self.diag()[0],2);self.assertEqual(m.word(HEAP+24),0)
        m.route_snapshot_fail=False;self.tick();self.assertEqual(self.diag()[0],3)
    def test_route_error_pins_before_HF_close(self):
        self.fixture(True);m=self.m;m.route_snapshot[2]=7;m.event(3);self.tick()
        self.assertEqual(self.diag()[:2],(6,4));self.assertEqual(m.word(HEAP+24),0)
    def test_final_route_restoration_blocks_completion(self):
        self.fixture();m=self.m;m.event(3);self.tick();self.tick()
        self.assertEqual(self.diag()[0],4)
        m.route_snapshot[0]=3;m.route_snapshot[6]=1;m.route_snapshot[8]=1;m.route_snapshot[23]=3
        self.assertEqual(self.tick(),1);self.assertEqual(self.diag()[0],4)
        m.route_snapshot=[0]*28;self.assertEqual(self.tick(),0)
    def test_timeout_retains_module_without_forced_close(self):
        self.fixture(True);m=self.m;m.dsp_busy=True;m.event(3)
        for _ in range(301):self.assertEqual(self.tick(),1)
        self.assertEqual(self.diag()[:2],(6,2));self.assertEqual(m.word(HEAP+24),0)
    def test_real_HFP_worker_unregisters_before_done(self):
        self.fixture(True);m=self.m;m.event(3);self.tick();m.pump()
        self.assertEqual(self.diag()[0],3)
        self.assertEqual(self.tick(),1)
        m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertEqual(self.tick(),1);self.assertEqual(self.tick(),0)
        self.assertEqual(self.diag()[0],5)
    def test_repeated_STOP_is_idempotent(self):
        self.fixture();m=self.m;m.dsp_busy=True
        for _ in range(4):self.assertEqual(m.event(3),1);self.assertEqual(m.command(2),0)
        self.assertEqual(m.dsp_calls.count('CANCEL'),1)
        self.assertNotIn('CANCEL',m.pcm_calls)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        hardware_executed=False,DSP_and_route_completions_mocked=True,forced_book_close_covered=False,
        launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
