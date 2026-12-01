"""Real ARM process loop and native AUC callbacks; OSE/DSP behavior modeled.

The test process has its own saved stack. Native callback execution, native
ACK arrival, cancellation and process wakeups are independently interleaved.
No HFP close barrier is assumed or installed on the phone.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_dsp_bridge_session import build,OUT
from build_ram_loader import ROOT,symbols,sha
from test_dsp_pcm_call_probe import Machine as BaseMachine
from test_bt_chip_capsule import HEAP
from test_bt_owner import WORKER,MMI
from test_auc_dispatch_capsule import AUC,SLOT,ORIGINAL
from test_bt_native import DATA,CODE,P

LIBRARY=0x600000
SESSION=HEAP+16

class Machine(BaseMachine):
    def __init__(self,blob,names,worker_names,library,entries,offsets):
        super().__init__(blob,names,worker_names)
        self.entries=entries;self.offsets=offsets;self.timeout_budget=0
        _,_,size,_,count,_,_,_=struct.unpack_from('<8I',library)
        image=bytearray(library[32:32+size])
        for i in range(count):
            off=struct.unpack_from('<I',library,32+size+i*4)[0]
            struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+LIBRARY)
        self.u.mem_map(LIBRARY,0x10000);self.u.mem_write(LIBRARY,bytes(image))
    def invoke(self,name,*args):return self.call(LIBRARY+self.entries[name],*args)
    def hook(self,u,address,size,data):
        r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        if address==0x4418fdd4:
            self.create_count+=1;self.entry=r[2]
            assert self.entry==LIBRARY+self.entries['dsp_session_entry']
            assert not self.in_worker and r[0]==0 and r[3]==16384
            result=0x20001 if self.create_fail else WORKER
        elif address==0x44ca5df8 and not self.in_auc:
            assert self.in_worker and r[0]==100 and self.word(r[1])==0
            if self.queue:result=self.queue.pop(0)
            elif self.timeout_budget:self.timeout_budget-=1;result=0
            else:self.blocked=True;u.emu_stop();return
        else:return super().hook(u,address,size,data)
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def state(self):return {name:self.word(SESSION+offset) for name,offset in self.offsets.items() if name!='size'}
    def request(self,action):return self.invoke('dsp_session_request',SESSION,action)
    def ack(self,tag=None,source=AUC,status=0):
        if tag is None:tag=self.state()['tag']
        ptr=self.allocate(12,0x3cae,source)
        self.u.mem_write(ptr,struct.pack('<II',0x3cae,tag)+bytes([status,0,0,0]))
        self.queue.append(ptr);self.pump()
    def tick(self,count=1):self.timeout_budget=count;self.pump()

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library,cls.entries=build();cls.offsets=json.loads((OUT/'offsets.json').read_text())
        baseline=ROOT/'build/dsp-pcm-call-probe-v1'
        cls.blob=(baseline/'capsule.ram').read_bytes()
        cls.names=symbols(baseline/'launcher.elf');cls.wn=symbols(baseline/'worker.elf')
    def setUp(self):
        self.m=Machine(self.blob,dict(self.names),self.wn,self.library,self.entries,self.offsets)
    def launch(self):
        self.assertEqual(self.m.invoke('dsp_session_create',SESSION),0)
        self.m.pump();self.assertEqual(self.m.state()['phase'],1)
    def begin(self):
        self.launch();self.assertEqual(self.m.request(1),0);self.m.pump()
        self.assertEqual(self.m.state()['phase'],2)
        self.assertEqual(len(self.m.auc_requests),1)
    def running(self):
        self.begin();self.m.execute_request();self.m.ack()
        self.assertEqual(self.m.state()['phase'],3)
        self.assertEqual(self.m.word(SLOT),ORIGINAL)
    def finish(self):
        self.assertEqual(self.m.request(2),0);self.m.pump()
        self.assertEqual(self.m.state()['phase'],4)
        self.m.execute_request();self.m.ack()
        self.assertEqual(self.m.state()['phase'],5)
        self.assertEqual(self.m.word(SLOT),ORIGINAL)
    def test_native_start_ack_then_distinct_stop_callback_restores(self):
        self.running();m=self.m
        self.assertTrue(m.code_matches(True));self.assertEqual(len(m.program_writes),74)
        self.assertEqual(m.state()['audio.callback_pid'],AUC)
        self.assertEqual(m.state()['audio.busy'],1);self.assertEqual(m.state()['audio.active'],0)
        self.finish()
        self.assertEqual(m.state()['audio.busy'],0);self.assertTrue(m.code_matches())
        self.assertEqual(len(m.program_writes),149);self.assertEqual(len(m.port_packets),12)
        self.assertEqual(m.state()['generation'],2)
        self.assertEqual([struct.unpack_from('<I',r,4)[0] for r in m.auc_requests],[0x435a0001,0x435a0002])
    def test_stop_before_start_is_dispatched_never_touches_AUC(self):
        self.launch();self.m.request(1);self.m.request(2);self.m.pump()
        self.assertEqual(self.m.state()['phase'],5)
        self.assertFalse(self.m.auc_requests);self.assertFalse(self.m.mmio)
    def test_cancel_pending_start_keeps_callback_until_matching_ack(self):
        self.begin();m=self.m;hook=m.word(SLOT)
        m.request(2);m.pump();self.assertEqual(m.word(SLOT),hook)
        self.assertEqual(len(m.auc_requests),1)
        m.execute_request();m.ack()
        self.assertEqual(m.state()['phase'],5);self.assertEqual(m.word(SLOT),ORIGINAL)
        self.assertFalse(m.program_writes)
    def test_cancel_after_start_callback_before_ack_queues_stop_only_after_ack(self):
        self.begin();m=self.m;m.execute_request();self.assertEqual(m.state()['lease.phase'],1)
        m.request(2);m.pump();self.assertEqual(len(m.auc_requests),1)
        m.ack();self.assertEqual(m.state()['phase'],4);self.assertEqual(len(m.auc_requests),2)
        m.execute_request();m.ack();self.assertEqual(m.state()['phase'],5);self.assertTrue(m.code_matches())
    def test_foreign_or_stale_ack_cannot_remove_callback(self):
        self.begin();m=self.m;hook=m.word(SLOT)
        m.ack(source=1);m.ack(tag=1)
        self.assertEqual(m.word(SLOT),hook);self.assertEqual(m.state()['phase'],2)
        m.execute_request();m.ack();self.finish()
    def test_late_native_ack_after_timeout_allows_verified_cleanup(self):
        self.begin();m=self.m;m.execute_request();m.tick(300)
        self.assertEqual(m.state()['phase'],6);self.assertNotEqual(m.word(SLOT),ORIGINAL)
        self.assertEqual(len(m.auc_requests),1)
        m.ack();self.assertEqual(m.state()['phase'],4)
        m.execute_request();m.ack();self.assertEqual(m.state()['phase'],5);self.assertTrue(m.code_matches())
    def test_missing_controller_keepalive_initiates_native_stop(self):
        self.running();self.m.tick(29);self.assertEqual(self.m.state()['phase'],3)
        self.m.tick();self.assertEqual(self.m.state()['phase'],4)
        self.m.execute_request();self.m.ack();self.assertTrue(self.m.code_matches())
    def test_keepalive_renews_wait_budget_without_touching_DSP(self):
        self.running();m=self.m;n=len(m.mmio);m.tick(29)
        self.assertEqual(m.request(3),0);m.pump();m.tick(29)
        self.assertEqual(m.state()['phase'],3);self.assertEqual(len(m.mmio),n)
        self.finish()
    def test_partial_stop_never_reports_done_or_retries(self):
        self.running();m=self.m;m.skip_restore=True
        m.request(2);m.pump();m.execute_request();m.ack()
        self.assertEqual(m.state()['phase'],6);self.assertEqual(m.state()['audio.monitor_dirty'],1)
        requests=len(m.auc_requests);m.request(2);m.pump();m.tick(300)
        self.assertEqual(len(m.auc_requests),requests);self.assertEqual(len(m.program_writes),75)
    def deferred(self):
        self.running();m=self.m;m.u.mem_write(0x4c0495c2,b'\2')
        m.request(2);m.pump();m.execute_request();m.ack()
        self.assertEqual(m.state()['phase'],7);self.assertEqual(m.state()['lease.phase'],6)
        self.assertEqual(m.state()['deferrals'],1)
        self.assertEqual(m.word(SLOT),ORIGINAL)
    def test_native_path_deferral_waits_without_DSP_and_finishes_after_stable_return(self):
        self.deferred();m=self.m;n=len(m.mmio);m.tick(20)
        self.assertEqual(len(m.mmio),n);self.assertEqual(len(m.auc_requests),2)
        m.u.mem_write(0x4c0495c2,b'\1');m.tick(2)
        self.assertEqual(len(m.auc_requests),2)
        m.u.mem_write(0x4c0495c2,b'\2');m.tick()
        m.u.mem_write(0x4c0495c2,b'\1');m.tick(3)
        self.assertEqual(m.state()['phase'],4);self.assertEqual(len(m.auc_requests),3)
        self.assertEqual(len(m.mmio),n)
        m.execute_request();m.ack()
        self.assertEqual(m.state()['phase'],5);self.assertTrue(m.code_matches())
        self.assertEqual(len(m.program_writes),149);self.assertEqual(len(m.port_packets),12)
    def test_persistent_second_path_has_bounded_wait_without_restore_or_resend(self):
        self.deferred();m=self.m;n=len(m.mmio);m.tick(300)
        self.assertEqual(m.state()['phase'],6);self.assertEqual(m.state()['error'],10)
        self.assertEqual(len(m.mmio),n);self.assertEqual(len(m.auc_requests),2)
        m.u.mem_write(0x4c0495c2,b'\1');m.tick(30)
        self.assertEqual(len(m.auc_requests),2)
    def test_path_count_race_at_callback_is_bounded_and_never_writes_DSP(self):
        self.deferred();m=self.m;n=len(m.mmio)
        for attempt in range(2,5):
            m.u.mem_write(0x4c0495c2,b'\1');m.tick(3)
            m.u.mem_write(0x4c0495c2,b'\2');m.execute_request();m.ack()
            self.assertEqual(m.state()['deferrals'],attempt)
        self.assertEqual(m.state()['phase'],6);self.assertEqual(m.state()['error'],10)
        self.assertEqual(len(m.mmio),n);self.assertEqual(len(m.program_writes),74)
    def test_lost_deferred_ack_cannot_start_another_native_request(self):
        self.running();m=self.m;m.u.mem_write(0x4c0495c2,b'\2')
        m.request(2);m.pump();m.execute_request();m.tick(300)
        self.assertEqual(m.state()['phase'],6)
        m.u.mem_write(0x4c0495c2,b'\1');m.tick(30)
        self.assertEqual(len(m.auc_requests),2);self.assertEqual(len(m.program_writes),74)
    def test_duplicate_control_commands_do_not_queue_multiple_starts(self):
        self.launch();m=self.m
        self.assertEqual(m.request(1),0)
        self.assertEqual(m.request(1),-1);m.pump();m.execute_request();m.ack()
        for _ in range(5):self.assertEqual(m.request(2),0)
        m.pump();self.assertEqual(len(m.auc_requests),2)
        m.execute_request();m.ack();self.assertEqual(m.state()['phase'],5)
    def test_foreign_hook_is_never_overwritten_on_ack(self):
        self.begin();m=self.m;m.execute_request();m.u.mem_write(SLOT,P(0x12345));m.ack()
        self.assertEqual(m.word(SLOT),0x12345);self.assertEqual(m.state()['phase'],6)
        self.assertEqual(m.state()['audio.active'],1)
    def test_GUI_module_erasure_does_not_destroy_dispatcher(self):
        self.running();self.m.u.mem_write(CODE,bytes(65536));self.finish()
        self.assertTrue(self.m.code_matches());self.assertFalse(self.m.allocations)
    def test_creation_error_never_starts_invalid_process(self):
        self.m.create_fail=True
        self.assertEqual(self.m.invoke('dsp_session_create',SESSION),-1)
        self.assertFalse(self.m.queue);self.assertFalse(self.m.allocations)
        self.assertEqual(self.m.state()['audio.pid'],0)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        hardware_executed=False,HFP_close_barrier_integrated=False,
        process_and_native_AUC_callbacks_executed=True,OSE_and_DSP_modeled=True,
        library_sha256=sha(Tests.library)),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
