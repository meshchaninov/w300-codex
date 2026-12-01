"""Execute launcher, independently relocated worker and original BT wrappers.

OSE scheduling, allocation, cache maintenance and GUI are mocked. The key
check destroys the module bank while native responses are pending: the
copied worker must still cancel and free its service without that bank.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_bt_capsule import build,OUT
from build_ram_loader import symbols,sha,ROOT
from test_bt_owner import WorkerMachine,MMI,WORKER,PID
from test_bt_native import NativeMachine,CODE,DATA,P
API=DATA+128;STATE=DATA+256;MESSAGE=DATA+2048;HEAP=0x400000
class Machine(WorkerMachine):
    def __init__(self,blob,names,worker_names):
        super().__init__(blob,names);self.worker_names=worker_names
        self.u.mem_map(HEAP,0x10000);self.u.mem_map(0x120000,4096)
        self.env=0;self.heap_allocs=0;self.heap_frees=[];self.cache=[]
        self.fail_alloc=False;self.fail_publish=False;self.ambiguous_publish=False;self.visible=[]
        self.u.mem_write(API,struct.pack('<5I',3,0,0x120001,0x120005,1))
    def hook(self,u,address,size,data):
        r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        result=0
        if address==0x453dc168:
            self.heap_allocs+=1;self.alloc_size=r[0]
            assert r[1:3]==[1,5] and r[0]<8192
            result=0 if self.fail_alloc else HEAP
        elif address==0x453dce9c:self.heap_frees.append(r[0])
        elif address==0x4418fe28:assert r[0]==MMI;result=123
        elif address in (0x44149d26,0x44149d3a):
            assert r[0]==123
            key=bytes(u.mem_read(r[1],19));assert key.startswith(b'codex_bt_capsule_1\0')
            if address==0x44149d26:result=0 if self.ambiguous_publish else self.env
            elif not self.fail_publish:self.env=r[2];result=1
        elif address in (0x441419ec,0x441419e0,0x44141a1c):
            self.cache.append((address,r[:2]))
        elif address==0x120000:
            raw=bytes(u.mem_read(r[1],80))
            end=next(i for i in range(0,len(raw),2) if raw[i:i+2]==b'\0\0')
            label=raw[:end].decode('utf-16le')
            self.visible.append(label)
        elif address==0x120004:assert r[1]==200
        else:
            if address==0x4418fdd4:
                self.code=self.word(HEAP+12)
                self.names['bt_owner_entry']=self.code+self.worker_names['bt_owner_entry']-CODE
            return super().hook(u,address,size,data)
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def event(self,event,data=0):return self.call('module_entry',API,STATE,event,data)
    def command(self,command):
        self.u.mem_write(MESSAGE,P(1)+bytes([command])+bytes(199))
        return self.event(4,MESSAGE)
    def state(self):return struct.unpack('<8I',self.u.mem_read(HEAP+16+60,32))
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(OUT/'worker.elf')
    def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names)
    def launch(self):
        self.assertEqual(self.m.event(1),0);self.m.pump()
        self.assertEqual(self.m.state()[4],2);self.assertEqual(self.m.state()[6],0)
    def test_worker_copy_relocated_before_process_creation(self):
        self.launch();m=self.m
        payload=(OUT/'worker.payload').read_bytes();size=self.plan['worker']['image_bytes']
        expected=bytearray(payload[32:32+size])
        for offset in self.plan['worker']['relocations']:
            struct.pack_into('<I',expected,offset,struct.unpack_from('<I',expected,offset)[0]+m.code)
        self.assertEqual(bytes(m.u.mem_read(m.code,size)),expected)
        self.assertEqual([a for a,_ in m.cache],[0x441419ec,0x441419e0,0x44141a1c,0x441419e0])
        self.assertEqual(m.create_count,1);self.assertEqual(m.heap_allocs,1)
        self.assertTrue(HEAP<=m.entry<HEAP+m.alloc_size)
    def test_reopen_reuses_copied_worker_and_heap(self):
        self.launch();self.m.event(3)
        self.m.u.mem_write(STATE,bytes(36));self.launch()
        self.assertEqual(self.m.create_count,1);self.assertEqual(self.m.heap_allocs,1)
    def test_destroy_module_bank_during_cancel_native_worker_still_drains(self):
        self.launch();m=self.m
        self.assertEqual(m.command(1),0);m.pump();self.assertEqual(m.state()[0],1)
        m.event(3);m.u.mem_write(CODE,bytes(65536))
        m.pump();m.reply(tag=0x43440002);m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(m.state()[0],0);self.assertEqual(m.state()[6],0)
        self.assertFalse(m.allocations);self.assertFalse(m.heap_frees)
        self.assertEqual(len(m.sent),2)
    def test_allocation_failure_never_creates_process(self):
        self.m.fail_alloc=True;self.assertEqual(self.m.event(1),-1)
        self.assertEqual(self.m.create_count,0)
    def test_publication_failure_frees_unpublished_allocation(self):
        self.m.fail_publish=True;self.assertEqual(self.m.event(1),-1)
        self.assertEqual(self.m.heap_frees,[HEAP]);self.assertEqual(self.m.create_count,0)
    def test_ambiguous_publication_retains_allocation_without_process(self):
        self.m.ambiguous_publish=True;self.assertEqual(self.m.event(1),-1)
        self.assertEqual(self.m.env,HEAP);self.assertFalse(self.m.heap_frees)
        self.assertEqual(self.m.create_count,0)
    def test_existing_different_payload_refused_without_overwrite(self):
        self.launch();self.m.event(3);self.m.u.mem_write(HEAP+4,P(0))
        self.assertEqual(self.m.event(1),-1);self.assertEqual(self.m.heap_allocs,1)
        self.assertEqual(self.m.create_count,1)
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,
        'module_bank_destroyed_with_native_reply_pending':True,
        'launcher_sha256':sha((OUT/'capsule.ram').read_bytes()),
        'worker_sha256':sha((OUT/'worker.payload').read_bytes())}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
