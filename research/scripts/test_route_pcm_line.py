"""Execute relocated native profile owner with explicit OSE interleavings.

Native APF file/codec effects are mocked; request ABI is independently checked
against the stock handler. Never claim acoustic success from these tests.
"""
import json
import struct
import unittest
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR
from test_bt_capsule import Machine as CapsuleMachine, HEAP, STATE, CODE
from test_bt_native import P, STACK, STOP
from test_bt_owner import MMI
from build_route_pcm_line import build, OUT
from build_ram_loader import symbols, sha

AUC = 0x9876
CALL = '/ifs/settings/acoustic/handset_0_call.apf'
RECORD = '/ifs/settings/acoustic/farfield_rec.apf'


class Machine(CapsuleMachine):
    def call(self, name, *args):
        # Relocation/copy plus this larger owner exceeds the older 20k bound.
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), (*args,0,0,0,0)[:4]):
            self.u.reg_write(reg, val)
        self.u.reg_write(UC_ARM_REG_SP, STACK); self.u.reg_write(UC_ARM_REG_LR, STOP | 1)
        entry = CODE + self.names[name] if isinstance(name, str) else name
        self.u.emu_start(entry | 1, STOP, count=100000)
        assert self.u.reg_read(UC_ARM_REG_PC) == STOP and self.u.reg_read(UC_ARM_REG_SP) == STACK
        result = self.u.reg_read(UC_ARM_REG_R0)
        return result if result < 0x80000000 else result - 0x100000000

    def __init__(self, blob, names, worker_names):
        wn = dict(worker_names); wn['bt_owner_entry'] = wn['bt_radio_entry']
        super().__init__(blob, names, wn)
        self.u.mem_map(0x4c048000, 0xc000)
        self.u.mem_write(0x4c0ba0bc, P(AUC))
        self.u.mem_write(0x4c04a748, P(0x448fc949) + P(0x448fca95))
        for index, name in enumerate((RECORD, CALL)):
            self.u.mem_write(0x4c04bbb8 + index * 4590, (name + '\0').encode('utf-16le'))
        self.u.mem_write(0x4c04a741, b'\0')
        self.requests = []; self.ticks = 0; self.fail_request = False; self.fail_cancel = False
        self.u.mem_write(0x4c0495ca, bytes.fromhex("0100785634120000887766554433"))
        self.u.mem_write(0x4c0489e9+184, b"\x20")
        self.u.mem_write(0x4c0489e9+196, b"\x14")

    def hook(self, u, address, size, data):
        r = [u.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)]
        result = 0
        if address in (0x44149d26, 0x44149d3a):
            assert r[0] == 123 and bytes(u.mem_read(r[1], 14)) == b'codex_route_2\0'
            result = self.env
            if address == 0x44149d3a: self.env = r[2]; result = 1
        elif address == 0x4418fce8 and r[1] == AUC:
            ptr = self.word(r[0]); n = self.allocations.pop(ptr); self.sources.pop(ptr)
            assert n == 16
            self.requests.append(bytes(u.mem_read(ptr, n))); u.mem_write(r[0], P(0))
        elif address == 0x4418fcdc and ((self.fail_request and r[1] == 0x3c76) or (self.fail_cancel and r[1] == 0x43445912)):
            result = 0
        elif address == 0x44ca5df8:
            assert self.in_worker and r[0] == 250 and self.word(r[1]) == 0
            if self.queue: result = self.queue.pop(0)
            elif self.ticks: self.ticks -= 1
            else: self.blocked = True; u.emu_stop(); return
        else:
            return super().hook(u, address, size, data)
        u.reg_write(UC_ARM_REG_R0, result); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def state(self):
        return struct.unpack('<28I', self.u.mem_read(HEAP + 16 + 28, 112))

    def reply(self, source=AUC, tag=None, status=0, apply=True):
        packet = self.requests[-1]
        if tag is None: tag = struct.unpack_from('<I', packet, 4)[0]
        if apply:
            index,count,value = struct.unpack_from('<HHH',packet,10)
            assert count == 1
            if index in (39,40):
                addr=0x4c0489e9+184
                mask,shift = (0xc0,6) if index==39 else (0x38,3)
                before=bytes(self.u.mem_read(addr,1))[0]
                self.u.mem_write(addr,bytes([(before&~mask)|(value<<shift)]))
            elif index == 51:
                addr=0x4c0489e9+196
                before=bytes(self.u.mem_read(addr,1))[0]
                self.u.mem_write(addr,bytes([(before&~4)|(value<<2)]))
            else:
                assert index in (61,62)
                self.u.mem_write(0x4c048797+index-61,bytes([value<<(2 if index==61 else 0)]))
        ptr = self.allocate(12, 0x3cae, source)
        self.u.mem_write(ptr,struct.pack('<II',0x3cae,tag)+bytes([status,0,0,0]))
        self.queue.append(ptr); self.pump()

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
    def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)
    def launch(self):
        self.assertEqual(self.m.event(1),0);self.m.pump()
        self.assertEqual(self.m.state()[0],0);self.assertEqual(self.m.state()[6],0)
    def begin(self):
        self.launch();self.assertEqual(self.m.command(1),0);self.m.pump()
        self.assertEqual(self.m.state()[0],1)
    def apply(self):
        self.begin()
        for _ in range(5):self.m.reply()
        self.assertEqual(self.m.state()[0],2)
    def restored(self,count):
        for _ in range(count):self.m.reply()
        self.assertEqual(self.m.state()[0],0)
        self.assertEqual(self.m.state()[6:9],(0,1,0))
        self.assertEqual(bytes(self.m.u.mem_read(0x4c0489e9+184,1)),b'\x20')
        self.assertEqual(bytes(self.m.u.mem_read(0x4c048797,2)),b'\0\0')
        self.assertEqual(bytes(self.m.u.mem_read(0x4c0495ca,14)),bytes.fromhex('0100785634120000887766554433'))
        self.assertEqual(bytes(self.m.u.mem_read(0x4c0489e9+196,1)),b'\x14')
        self.assertFalse(self.m.allocations)
    def test_five_native_requests_and_reverse_restore_with_existing_owner(self):
        self.apply();m=self.m
        for i,(index,value) in enumerate(((39,2),(40,2),(61,1),(62,2),(51,0))):
            self.assertEqual(m.requests[i],struct.pack('<IIHHHH',0x3c76,0x435b0001+i,0,index,1,value))
        m.command(2);m.pump();self.restored(5)
        self.assertEqual([struct.unpack_from('<H',p,10)[0] for p in m.requests[5:]],[51,62,61,40,39])
        self.assertEqual(m.state()[9:11],(5,5))
    def test_cancel_at_each_pending_field_and_module_erasure(self):
        for done in range(5):
            self.setUp();self.begin();m=self.m
            for _ in range(done):m.reply()
            m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
            self.assertEqual(len(m.requests),done+1)
            m.reply();self.restored(done+1)
    def test_cancel_before_apply(self):
        self.launch();m=self.m;m.command(1);m.event(3);m.pump()
        self.assertFalse(m.requests);self.assertEqual(m.state()[6],0)
    def test_unrelated_and_stale_replies_ignored(self):
        self.begin();m=self.m;m.reply(source=42,apply=False);m.reply(tag=7,apply=False)
        self.assertEqual(len(m.requests),1);self.assertEqual(m.state()[0],1)
        m.command(2);m.pump();m.reply();self.restored(1)
    def test_restore_pcm_before_auc_close_then_remaining_fields(self):
        self.apply();m=self.m;m.u.mem_write(0x4c0495c2,b'\1');m.command(2);m.pump()
        self.assertEqual(m.state()[0],3)
        self.assertEqual(struct.unpack_from('<HHH',m.requests[-1],10),(51,1,1))
        m.reply();self.assertEqual(m.state()[0],4)
        self.assertEqual(bytes(m.u.mem_read(0x4c0489e9+196,1)),b'\x14')
        m.ticks=3;m.pump();self.assertEqual(len(m.requests),6)
        m.u.mem_write(0x4c0495c2,b'\0');m.ticks=1;m.pump();self.restored(4)
    def test_playback_profile_supported_but_unrelated_profile_refused(self):
        for name,expected in (('/ifs/settings/acoustic/farfield_play.apf',3),('/ifs/settings/acoustic/unknown.apf',0)):
            self.setUp();m=self.m
            m.u.mem_write(0x4c04bbb8,(name+'\0').encode('utf-16le'))
            self.launch();self.assertEqual(m.state()[13],expected)
            m.command(1);m.pump()
            if expected:
                for _ in range(5):m.reply()
                self.assertEqual(m.state()[0],2)
                m.command(2);m.pump();self.restored(5)
            else:self.assertFalse(m.requests)
    def test_pcm_changed_by_foreign_owner_pins_without_overwrite(self):
        self.apply();m=self.m;m.u.mem_write(0x4c0489e9+196,b'\x14');m.command(2);m.pump()
        self.assertEqual(m.state()[0],5);self.assertEqual(len(m.requests),5)
    def test_restore_each_field_failure_pins_without_retry(self):
        for restored in range(5):
            self.setUp();self.apply();m=self.m;m.command(2);m.pump()
            for _ in range(restored):m.reply()
            m.reply(status=6);n=len(m.requests)
            self.assertEqual(m.state()[0],5)
            m.command(2);m.pump();self.assertEqual(len(m.requests),n)
    def test_pcm_already_enabled_preserved(self):
        m=self.m;m.u.mem_write(0x4c0489e9+196,b'\x10');self.apply()
        self.assertEqual(m.state()[26:28],(0,0))
        m.command(2);m.pump()
        for _ in range(5):m.reply()
        self.assertEqual(m.state()[0],0)
        self.assertEqual(bytes(m.u.mem_read(0x4c0489e9+196,1)),b'\x10')
    def test_cancel_allocation_failure_observed_by_worker(self):
        self.apply();m=self.m;m.fail_cancel=True;m.event(3);m.ticks=1;m.pump();self.restored(5)
    def test_native_partial_failure_restores_only_touched_fields(self):
        for done in range(5):
            for applied in (False,True):
                self.setUp();self.begin();m=self.m
                for _ in range(done):m.reply()
                m.reply(status=6,apply=applied);self.restored(done+1)
                self.assertEqual(m.state()[2],4)
    def test_restore_failure_pins_and_never_retries(self):
        self.apply();m=self.m;m.command(2);m.pump();m.reply(status=6)
        n=len(m.requests);self.assertEqual(m.state()[0],5)
        self.assertEqual(m.command(1),-1);m.command(2);m.pump();self.assertEqual(len(m.requests),n)
    def test_owner_profile_and_field_changes_not_overwritten(self):
        for addr,data in ((0x4c0495cc,P(99)),(0x4c0495d4,P(99)),(0x4c04a741,b'\2'),
                          (0x4c048797,b'\x08'),(0x4c0489e9+184,b'\0')):
            self.setUp();self.apply();m=self.m;m.u.mem_write(addr,data);m.command(2);m.pump()
            self.assertEqual(m.state()[0],5);self.assertEqual(len(m.requests),5)
    def test_ownership_change_while_pending_pins_on_ack(self):
        self.begin();m=self.m;m.u.mem_write(0x4c0495cc,P(99));m.reply()
        self.assertEqual(m.state()[0],5);self.assertEqual(len(m.requests),1)
    def test_callback_accessory_and_transition_guards(self):
        for addr,data in ((0x4c04a748,P(0)),(0x4c04a74c,P(0)),(0x4c04a738,b'\1'),
                          (0x4c0495db,b'\1'),(0x4c0495c2,b'\2'),(0x4c048797+29,b'\1'),
                          (0x4c048797,b'\xff')):
            self.setUp();self.launch();m=self.m;m.u.mem_write(addr,data);m.command(1);m.pump()
            self.assertFalse(m.requests);self.assertEqual(m.state()[2],1)
    def test_initial_allocation_failure_has_no_mutation(self):
        self.launch();m=self.m;m.fail_request=True;m.command(1);m.pump()
        self.assertFalse(m.requests);self.assertEqual(m.state()[0],0)
        self.assertEqual(m.state()[6],0)
    def test_pending_request_is_never_resent(self):
        self.begin();m=self.m
        for _ in range(10):self.assertEqual(m.command(1),-1)
        self.assertEqual(len(m.requests),1)
    def test_reopen_reuses_persistent_worker(self):
        self.apply();m=self.m;m.command(2);m.pump();self.restored(5);m.event(3)
        m.u.mem_write(STATE,bytes(116));self.launch()
        self.assertEqual(m.create_count,1);self.assertEqual(m.heap_allocs,1)
    def test_firmware_guard(self):
        self.m.u.mem_write(0x44c03edc,P(0));self.assertEqual(self.m.event(1),-1)
        self.assertEqual(self.m.create_count,0)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
       hardware_executed=False,native_codec_effects_mocked=True,
       launcher_sha256=sha((OUT/'capsule.ram').read_bytes())),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
