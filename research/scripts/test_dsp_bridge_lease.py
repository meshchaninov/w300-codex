"""Execute split ARM transactions; model DSP MMIO/IRQ, no phone access.

The persistent dispatcher and close barrier are intentionally NOT mocked as
implemented. This proves only that start returns with running candidate code,
and a later AUC-context stop restores it using the existing transaction path.
"""
import json,struct,unittest
from build_dsp_bridge_lease import build,OUT
from build_ram_loader import ROOT,symbols,sha
from test_dsp_pcm_call_probe import Machine as BaseMachine
from test_bt_chip_capsule import HEAP
from test_dsp_same_value import GATE

LIBRARY=0x600000
LEASE=0x60f000
OWNER=HEAP+16

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library,cls.entries=build()
        baseline=ROOT/'build/dsp-pcm-call-probe-v1'
        cls.blob=(baseline/'capsule.ram').read_bytes()
        cls.names=symbols(baseline/'launcher.elf');cls.worker_names=symbols(baseline/'worker.elf')
    def setUp(self):
        self.m=BaseMachine(self.blob,dict(self.names),self.worker_names)
        self.assertEqual(self.m.event(1),0);self.m.pump()
        b=self.library
        _,_,size,_,count,_,_,_=struct.unpack_from('<8I',b)
        image=bytearray(b[32:32+size])
        for i in range(count):
            off=struct.unpack_from('<I',b,32+size+i*4)[0]
            struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+LIBRARY)
        self.m.u.mem_map(LIBRARY,0x10000);self.m.u.mem_write(LIBRARY,bytes(image))
    def call(self,name,owner=OWNER,native=True):
        self.m.in_auc=native
        try:return self.m.call(LIBRARY+self.entries[name],owner,LEASE)
        finally:self.m.in_auc=False
    def phase(self):return self.m.word(LEASE)
    def start(self):
        self.assertEqual(self.call('dsp_lease_start'),0)
        self.assertEqual(self.phase(),1)
        self.assertEqual(len(self.m.port_packets),4)
        self.assertEqual(len(self.m.program_writes),74)
        self.assertTrue(self.m.code_matches(True))
        self.assertEqual(self.m.pairs[0x2e44],0x10001)
    def test_start_returns_with_audio_running_and_no_long_wait(self):
        self.start()
        self.assertEqual(self.m.timed_waits,[40,40])
        self.assertEqual(self.m.word(OWNER+260),1)
        self.assertEqual(self.m.ports[0x4007],0x3000)
        self.assertEqual(self.m.ports[0x4008],0x1010)
        # Calling unrelated GUI code is possible between AUC transactions.
        count=len(self.m.mmio);self.m.event(2)
        self.assertEqual(len(self.m.mmio),count)
        self.assertEqual(self.phase(),1)
    def test_changed_original_code_is_reported_without_program_or_port_writes(self):
        word=0x86;expected=self.m.pairs[word];actual=expected^1
        self.m.pairs[word]=actual
        self.assertEqual(self.call('dsp_lease_start'),1)
        self.assertEqual(self.phase(),4)
        self.assertFalse(self.m.program_writes or self.m.port_packets)
        self.assertEqual(self.m.word(OWNER+264),word)
        self.assertEqual(self.m.word(OWNER+268),expected)
        self.assertEqual(self.m.word(OWNER+272),actual)
        self.assertEqual(self.m.pairs[word],actual)
    def test_separate_stop_restores_exact_program_and_physical_slots(self):
        self.start();self.assertEqual(self.call('dsp_lease_stop'),0)
        self.assertEqual(self.phase(),4)
        self.assertTrue(self.m.code_matches())
        self.assertEqual(len(self.m.program_writes),149)
        self.assertEqual(len(self.m.port_packets),12)
        self.assertEqual((self.m.ports[0x4007],self.m.ports[0x4008]),(0,0))
        self.assertEqual(self.m.word(OWNER+260),0)
        self.assertEqual(self.m.pairs[0x2e44],0x10001)
    def test_duplicate_start_and_stop_never_repeat_transactions(self):
        self.start();n=len(self.m.mmio)
        self.assertEqual(self.call('dsp_lease_start'),-1);self.assertEqual(len(self.m.mmio),n)
        self.assertEqual(self.call('dsp_lease_stop'),0);n=len(self.m.mmio)
        self.assertEqual(self.call('dsp_lease_stop'),0);self.assertEqual(len(self.m.mmio),n)
        self.assertEqual(self.call('dsp_lease_start'),-1);self.assertEqual(len(self.m.mmio),n)
    def test_start_and_stop_require_native_AUC_context(self):
        self.assertEqual(self.call('dsp_lease_start',native=False),-1)
        self.assertFalse(self.m.mmio)
        self.start();n=len(self.m.mmio)
        self.assertEqual(self.call('dsp_lease_stop',native=False),-1)
        self.assertEqual(len(self.m.mmio),n);self.assertEqual(self.phase(),1)
    def test_foreign_path_change_pins_without_accessing_DSP(self):
        for address,value in ((0x4c0495c2,b'\0'),(0x4c049675,b'\2'),(0x4c04966f,b'\1')):
            self.setUp();self.start();n=len(self.m.mmio)
            self.m.u.mem_write(address,value)
            self.assertEqual(self.call('dsp_lease_stop'),-1)
            self.assertEqual(self.phase(),3);self.assertEqual(len(self.m.mmio),n)
            self.assertEqual(len(self.m.program_writes),74)
    def test_cancel_after_start_does_not_skip_restoration(self):
        self.start();self.m.u.mem_write(OWNER+8,struct.pack('<I',1))
        self.assertEqual(self.call('dsp_lease_stop'),0);self.assertTrue(self.m.code_matches())
    def test_each_stop_guard_refusal_is_retained_without_DSP_writes(self):
        cases=[(0x4c0495c2,b'\0'),(0x4c04966f,b'\1'),(0x4c049670,b'\1'),
               (0x4c049671,b'\0'),(0x4c049672,b'\0'),(0x4c049673,b'\0'),
               (0x4c049675,b'\2'),(0x4c04967c,b'\2'),
               (OWNER+252,struct.pack('<I',0)),(OWNER+260,struct.pack('<I',0)),
               (OWNER+256,struct.pack('<I',73)),(OWNER+220,struct.pack('<I',3)),
               (OWNER+216,struct.pack('<I',1))]
        for bit,(address,value) in enumerate(cases):
            with self.subTest(bit=bit):
                self.setUp();self.start();n=len(self.m.mmio)
                original=bytes(self.m.u.mem_read(address,len(value)))
                self.m.u.mem_write(address,value)
                self.assertEqual(self.call('dsp_lease_stop'),-1)
                self.assertEqual(self.phase(),3)
                snapshot=bytes(self.m.u.mem_read(OWNER+184,32))
                words=struct.unpack('<8I',snapshot)
                self.assertEqual(words[0],16);self.assertEqual(words[2],1<<bit)
                self.assertEqual(words[7]>>16,74)
                self.assertEqual(len(self.m.mmio),n)
                self.assertEqual(len(self.m.port_packets),4)
                self.assertEqual(len(self.m.program_writes),74)
                self.m.u.mem_write(address,original)
                self.assertEqual(self.call('dsp_lease_stop'),-1)
                self.assertEqual(bytes(self.m.u.mem_read(OWNER+184,32)),snapshot)
                self.assertEqual(len(self.m.mmio),n)
    def test_extra_native_path_defers_before_DSP_and_rechecks_on_return(self):
        self.start();n=len(self.m.mmio);self.m.u.mem_write(0x4c0495c2,b'\2')
        self.assertEqual(self.call('dsp_lease_stop'),2);self.assertEqual(self.phase(),6)
        self.assertEqual(len(self.m.mmio),n);self.assertEqual(len(self.m.port_packets),4)
        self.assertEqual(len(self.m.program_writes),74)
        self.m.u.mem_write(0x4c0495c2,b'\1')
        self.assertEqual(self.call('dsp_lease_stop'),0);self.assertEqual(self.phase(),4)
        self.assertTrue(self.m.code_matches());self.assertEqual(len(self.m.program_writes),149)
    def test_deferred_STOP_still_refuses_changed_endpoints(self):
        self.start();self.m.u.mem_write(0x4c0495c2,b'\2')
        self.assertEqual(self.call('dsp_lease_stop'),2);n=len(self.m.mmio)
        self.m.u.mem_write(0x4c0495c2,b'\1');self.m.u.mem_write(0x4c049675,b'\2')
        self.assertEqual(self.call('dsp_lease_stop'),-1);self.assertEqual(self.phase(),3)
        self.assertEqual(len(self.m.mmio),n)
    def test_cancel_during_patch_restores_without_leasing(self):
        self.m.cancel_on_write=24
        self.assertEqual(self.call('dsp_lease_start'),1)
        self.assertEqual(self.phase(),4);self.assertTrue(self.m.code_matches())
        self.assertFalse(self.m.io_writes)
    def test_stop_transport_uncertainty_never_retries_or_erases_code(self):
        for command in range(5,13):
            self.setUp();self.start();self.m.ack_timeout=command
            self.assertEqual(self.call('dsp_lease_stop'),-1)
            self.assertEqual(self.phase(),3)
            self.assertEqual(len(self.m.port_packets),command)
            count=len(self.m.mmio)
            self.assertEqual(self.call('dsp_lease_stop'),-1)
            self.assertEqual(len(self.m.mmio),count)
    def test_unexecuted_restore_retains_only_restore_program(self):
        self.start();self.m.skip_restore=True
        self.assertEqual(self.call('dsp_lease_stop'),-1)
        self.assertEqual(self.phase(),3)
        self.assertEqual(len(self.m.program_writes),75)
        self.assertEqual(self.m.word(OWNER+260),1)
    def test_corrupted_helper_is_not_masked_as_scratch(self):
        for address in (0xe2,0xe4):
            self.setUp();self.start();self.m.pairs[address]^=1
            self.assertEqual(self.call('dsp_lease_stop'),-1)
            self.assertEqual(self.phase(),3);self.assertEqual(len(self.m.program_writes),74)
    def test_independent_debug_gate_state_restored_each_callback(self):
        for initial,second in ((0,0x5dfb),(4,0),(0xffff,0x5dff)):
            self.setUp();self.m.u.mem_write(GATE,struct.pack('<H',initial));self.start()
            self.assertEqual(int.from_bytes(self.m.u.mem_read(GATE,2),'little'),initial)
            self.m.u.mem_write(GATE,struct.pack('<H',second))
            self.assertEqual(self.call('dsp_lease_stop'),0)
            self.assertEqual(int.from_bytes(self.m.u.mem_read(GATE,2),'little'),second)
    def test_bad_original_program_never_starts_or_writes(self):
        self.m.pairs[0x100]^=1
        self.assertEqual(self.call('dsp_lease_start'),1)
        self.assertEqual(self.phase(),4);self.assertFalse(self.m.program_writes)
        self.assertFalse(self.m.port_packets)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        hardware_executed=False,native_dispatcher_integrated=False,close_barrier_integrated=False,
        library_sha256=sha(Tests.library)),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
