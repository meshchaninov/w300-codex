"""Execute launcher, independently relocated worker and original BT wrappers.

OSE scheduling, allocation, cache maintenance and GUI are mocked. The key
check destroys the module bank while native responses are pending: the
copied worker must still cancel and free its service without that bank.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_bt_dte_capsule import build,OUT
from build_ram_loader import symbols,sha,ROOT
from test_bt_owner import WorkerMachine,MMI,WORKER,PID
from test_bt_native import NativeMachine,CODE,DATA,P
API=DATA+128;STATE=DATA+256;MESSAGE=DATA+2048;HEAP=0x400000
class Machine(WorkerMachine):
    def __init__(self,blob,names,worker_names):
        super().__init__(blob,names);self.worker_names=worker_names
        self.u.mem_map(HEAP,0x10000);self.u.mem_map(0x120000,4096)
        self.u.mem_map(0x4c020000,0x30000);self.u.mem_write(0x4c03a0f8,P(0x999));self.u.mem_write(0x4c023078,P(0x443d9ce0))
        self.env=0;self.heap_allocs=0;self.heap_frees=[];self.cache=[]
        self.fail_alloc=False;self.fail_publish=False;self.ambiguous_publish=False;self.visible=[]
        self.u.mem_write(API,struct.pack('<5I',3,0,0x120001,0x120005,1))
    def hook(self,u,address,size,data):
        r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        result=0
        if 0x449a1000<=address<0x449a2970:return
        if address==0x44c9db54:
            result=self.allocate(r[0],r[1],WORKER)
        elif address==0x44c9db5c:
            ptr=self.word(r[0]);n=self.allocations.pop(ptr)
            assert r[1] in (PID,0x999)
            self.sent.append(bytes(u.mem_read(ptr,n)));u.mem_write(r[0],P(0))
        elif address in (0x44ca6270,0x44ca5314):
            return WorkerMachine.hook(self,u,0x4418fd38 if address==0x44ca6270 else 0x4418fd08,size,data)
        elif address==0x44ca5df8:assert r[0]==0
        elif address==0x44bfe668:pass
        elif address==0x44ca3be8:result=WORKER
        elif address==0x453dc168:
            self.heap_allocs+=1;self.alloc_size=r[0]
            assert r[1:3]==[1,5] and r[0]<8192
            result=0 if self.fail_alloc else HEAP
        elif address==0x453dce9c:self.heap_frees.append(r[0])
        elif address==0x4418fe28:assert r[0]==MMI;result=123
        elif address in (0x44149d26,0x44149d3a):
            assert r[0]==123
            key=bytes(u.mem_read(r[1],19));assert key.startswith(b'codex_bt_dte_1\0')
            if address==0x44149d26:result=0 if self.ambiguous_publish else self.env
            elif not self.fail_publish:self.env=r[2];result=1
        elif address in (0x441419ec,0x441419e0,0x44141a1c):
            self.cache.append((address,r[:2]))
        elif address==0x120000:
            label=bytes(u.mem_read(r[1],80)).decode('utf-16le').split('\0')[0]
            self.visible.append(label)
        elif address==0x120004:assert r[1]==200
        else:
            if address==0x4418fdd4:
                self.code=self.word(HEAP+12)
                self.names['bt_owner_entry']=self.code+self.worker_names['bt_dte_owner_entry']-CODE
            return super().hook(u,address,size,data)
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def call(self,name,*args):
        from test_bt_native import REGS,STACK,STOP
        from unicorn.arm_const import UC_ARM_REG_SP
        u=self.u
        for reg,val in zip(REGS,(*args,0,0,0,0)[:4]):u.reg_write(reg,val)
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start((CODE+self.names[name])|1,STOP,count=150000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        r=u.reg_read(UC_ARM_REG_R0);return r if r<0x80000000 else r-0x100000000
    def event(self,event,data=0):return self.call('module_entry',API,STATE,event,data)
    def command(self,command):
        self.u.mem_write(MESSAGE,P(1)+bytes([command])+bytes(199))
        return self.event(4,MESSAGE)
    def state(self):return struct.unpack('<16I',self.u.mem_read(HEAP+16+748,64))

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(OUT/'worker.elf')
    def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names)
    def launch(self):
        self.assertEqual(self.m.event(1),0);self.m.pump()
        self.assertEqual(self.m.state()[4],2);self.assertEqual(self.m.state()[6],0)
    def listen(self):
        self.launch();self.assertEqual(self.m.command(1),0);self.m.pump()
        self.m.reply(tag=0x43440002)
        self.assertEqual(self.m.state()[0],2);self.assertEqual(self.m.state()[8],1)
    def native(self,b):
        m=self.m;ptr=m.allocate(len(b),struct.unpack_from('<I',b)[0],PID)
        m.u.mem_write(ptr,b);m.queue.append(ptr);m.pump()
    def connection(self,sub):
        b=bytearray(32);struct.pack_into('<I',b,0,0x41b);b[4]=sub
        struct.pack_into('<I',b,8,0x8001);struct.pack_into('<H',b,16,128);b[18]=1
        self.native(bytes(b))
    def test_claim_register_cancel_release(self):
        self.listen();m=self.m
        self.assertEqual(m.word(0x4c04e47c),WORKER)
        m.command(2);m.pump();m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertEqual(m.word(0x4c023078),0x443d9ce0)
        self.assertFalse(m.allocations)
    def test_data_echo_and_close_through_original_native_code(self):
        self.listen();m=self.m;self.connection(0)
        self.assertEqual(m.state()[10],1);self.assertEqual(m.state()[9],0x8001)
        b=b'Codex echo test\r';self.native(P(0x8001)+struct.pack('<H',len(b))+b)
        self.assertEqual(m.state()[12:14],(len(b),len(b)))
        self.assertEqual(m.sent[-1][:6+len(b)],P(0x8001)+struct.pack('<H',len(b))+b)
        self.connection(1);self.assertEqual(m.state()[11],1)
        m.command(2);m.pump();m.reply(0x3ec9,tag=0x43440002)
        self.assertFalse(m.allocations);self.assertEqual(m.state()[6],0)
    def test_destroy_module_while_connected_drains_without_stale_callbacks(self):
        self.listen();m=self.m;self.connection(0)
        m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(m.state()[8],1) # cannot release a connected channel
        self.connection(1)
        self.assertEqual(m.state()[8],0);self.assertEqual(m.state()[6],0)
        self.assertFalse(m.allocations);self.assertFalse(m.heap_frees)
    def test_cancel_before_register_ack(self):
        self.launch();m=self.m;m.command(1);m.pump();m.event(3);m.pump()
        m.reply(tag=0x43440002);m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(m.state()[6],0);self.assertFalse(m.allocations)
    def test_protocol_owned_by_other_process_is_untouched(self):
        self.launch();m=self.m;m.u.mem_write(0x4c04e47c,P(0x111))
        m.command(1);m.pump()
        self.assertEqual(m.state()[2],0xd001);self.assertEqual(m.state()[6],0)
        self.assertEqual(m.word(0x4c04e47c),0x111)
    def test_reuses_copied_worker(self):
        self.launch();m=self.m;m.event(3);m.u.mem_write(STATE,bytes(68));self.launch()
        self.assertEqual(m.heap_allocs,1);self.assertEqual(m.create_count,1)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,
        'original_DTE_code_executed':True,'module_erased_with_live_channel':True,
        'launcher_sha256':sha((OUT/'capsule.ram').read_bytes()),'hardware_verified':False},indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
