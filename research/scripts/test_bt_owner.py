"""Execute resident Bluetooth worker and original request wrappers with OSE queues mocked.

Separately saved MMI and worker contexts have distinct stacks. Explicit
interleavings cover closure/cancel, stale/foreign signals and reuse. No hardware IO.
"""
import json
import struct
import unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_CPSR
from test_bt_native import NativeMachine,ROOT,FLAGS,run,symbols,CODE,DATA,STOP,PID,P

OUT=ROOT/'build/bt-owner-candidate'
OWNER=DATA+512
MMI=0x777
WORKER=0x888
WORKER_STACK=0x304000
INIT,PROBE,CANCEL=0x43445810,0x43445811,0x43445812

def build():
    OUT.mkdir(exist_ok=True)
    objects=[]
    for stem in ('bt_native','bt_service','bt_owner'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    obj=OUT/'entry.o';objects.append(str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm7tdmi','-c',str(ROOT/'native/ram/bt_owner_entry.S'),'-o',str(obj))
    elf=OUT/'worker-test.elf'
    ld=OUT/'worker-test.ld'
    ld.write_text('ENTRY(bt_owner_probe)\nSECTIONS { . = 0x200000; .image : { *(.text*) *(.rodata*) } .forbidden : { *(.data*) *(.bss*) *(COMMON) } ASSERT(SIZEOF(.forbidden)==0,"No static state") /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) } }\n')
    run('arm-none-eabi-ld','-T',str(ld),'-o',str(elf),*objects)
    binary=OUT/'worker-test.bin'
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.image',str(elf),str(binary))
    image=binary.read_bytes();names={k:v-CODE for k,v in symbols(elf).items()}
    # Harness envelope around a FIXED-address resident test image. No RAM
    # relocation validation is relaxed and no uploadable .ram is written.
    blob=struct.pack('<8I',0x314d4152,1,len(image),names['bt_owner_probe']|1,0,0,106,0)+image
    return blob,names

class WorkerMachine(NativeMachine):
    def __init__(self,blob,names):
        super().__init__(blob,names)
        self.u.mem_map(0x300000,0x4000)
        self.queue=[];self.sources={};self.context=None;self.in_worker=False
        self.create_count=0;self.create_fail=False;self.blocked=False;self.entry=None
        self.ose_calls=[]
    def allocate(self,length,id,source):
        ptr=self.next;self.next+=(length+31)&~31
        self.allocations[ptr]=length;self.sources[ptr]=source
        self.u.mem_write(ptr,P(id)+bytes(length-4))
        return ptr
    def hook(self,u,address,size,_):
        funcs={0x4418fcdc:'alloc',0x4418fcf8:'receive',0x4418fce8:'send',
               0x4418fd38:'sender',0x4418fd08:'free',0x4418fdf0:'current',
               0x4418fdd4:'create',0x4418fff4:'start'}
        f=funcs.get(address)
        if not f:return super().hook(u,address,size,_)
        self.ose_calls.append((f,self.in_worker))
        r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        ret=0
        if f=='alloc':ret=self.allocate(r[0],r[1],WORKER if self.in_worker else MMI)
        elif f=='receive':
            assert self.in_worker
            selection=self.word(r[0]);assert selection in (0,1)
            if not self.queue:
                self.blocked=True;u.emu_stop();return
            ret=self.queue.pop(0)
            if selection==1:assert self.word(ret)==self.word(r[0]+4)==INIT
        elif f=='send':
            assert r[1]==WORKER
            ptr=self.word(r[0]);self.queue.append(ptr);u.mem_write(r[0],P(0))
        elif f=='sender':ret=self.sources[self.word(r[0])]
        elif f=='free':
            ptr=self.word(r[0]);self.allocations.pop(ptr);self.sources.pop(ptr)
            u.mem_write(r[0],P(0))
        elif f=='current':ret=WORKER if self.in_worker else MMI
        elif f=='create':
            assert not self.in_worker and r[0]==0 and r[3]==16384
            sp=u.reg_read(UC_ARM_REG_SP)
            assert [self.word(sp+i*4) for i in range(6)]==[30,0,0,0,0,0]
            self.create_count+=1;self.entry=r[2]
            assert self.entry==CODE+self.names['bt_owner_entry'] and not self.entry&3
            ret=0 if self.create_fail else WORKER
        elif f=='start':assert r[0]==WORKER
        u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def pump(self):
        u=self.u;parent=u.context_save()
        self.in_worker=True;self.blocked=False
        if self.context:
            u.context_restore(self.context)
            entry=u.reg_read(UC_ARM_REG_PC)|(1 if u.reg_read(UC_ARM_REG_CPSR)&32 else 0)
        else:
            entry=self.entry;u.reg_write(UC_ARM_REG_SP,WORKER_STACK);u.reg_write(UC_ARM_REG_LR,STOP)
        try:
            u.emu_start(entry,STOP,count=50000)
            assert self.blocked,'Worker failed to return to receive()'
            self.context=u.context_save()
        finally:self.in_worker=False;u.context_restore(parent)
    def reply(self,id=0x3ec8,status=0,source=PID,tag=0x43440001):
        ptr=self.allocate(20,id,source)
        self.u.mem_write(ptr,struct.pack('<IIIIBBBB',id,tag,status,0x12345678,33,0,9,0))
        self.queue.append(ptr);self.pump()
    def snapshot(self):
        assert self.call('bt_owner_snapshot',OWNER,DATA+256)==0
        return struct.unpack('<8I',self.u.mem_read(DATA+256,32))

class OwnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):self.m=WorkerMachine(self.blob,self.names)
    def launch(self):
        self.assertEqual(self.m.call('bt_owner_probe',OWNER,1),0)
        self.m.pump()
        self.assertEqual(self.m.snapshot()[0],1)
    def test_register_remove_and_reuse_same_resident_process(self):
        self.launch();self.m.reply()
        self.assertEqual(self.m.snapshot()[0],3)
        self.assertEqual(self.m.snapshot()[4],1)
        self.m.reply(0x3ec9)
        self.assertEqual(self.m.snapshot()[6],0)
        self.assertEqual(self.m.call('bt_owner_probe',OWNER,1),0);self.m.pump()
        self.m.reply(tag=0x43440002);self.m.reply(0x3ec9,tag=0x43440002)
        self.assertEqual(self.m.create_count,1)
        self.assertFalse(self.m.allocations)
        self.assertEqual(len(self.m.sent),4)
    def test_cancel_before_worker_start(self):
        self.assertEqual(self.m.call('bt_owner_probe',OWNER,1),0)
        self.m.call('bt_owner_cancel',OWNER);self.m.pump()
        self.assertEqual(self.m.snapshot()[6],1)
        self.m.reply();self.m.reply(0x3ec9)
        self.assertEqual(self.m.snapshot()[6],0)
        self.assertFalse(self.m.allocations)
    def test_cancel_pending_reply_and_detached_ui(self):
        self.launch();self.m.call('bt_owner_cancel',OWNER);self.m.pump()
        # From here the worker is resumed with no MMI timer/Book callback.
        self.m.reply();self.m.reply(0x3ec9)
        self.assertEqual(self.m.word(OWNER+4),0)
        self.assertFalse(self.m.allocations)
    def test_duplicate_start_and_cancel_do_not_flood_queue(self):
        self.launch();self.assertEqual(self.m.call('bt_owner_probe',OWNER,1),-1)
        for _ in range(10):self.m.call('bt_owner_cancel',OWNER)
        self.assertEqual(len(self.m.queue),1)
        self.m.pump();self.m.reply();self.m.reply(0x3ec9)
    def test_foreign_and_stale_native_replies_are_ignored(self):
        self.launch();self.m.reply(source=0x999);self.m.reply(tag=0x43440000)
        self.assertEqual(len(self.m.sent),1)
        self.assertEqual(self.m.snapshot()[0],1)
        self.assertEqual(self.m.snapshot()[5],2)
        self.m.reply();self.m.reply(0x3ec9)
    def test_remove_error_remains_owned_without_automatic_retry_loop(self):
        self.launch();self.m.reply();self.m.reply(0x3ec9,status=3)
        self.assertEqual(self.m.snapshot()[0],4)
        self.assertEqual(self.m.snapshot()[6],1)
        self.m.reply(0x3ec9,status=3)
        self.assertEqual(len(self.m.sent),2)
    def test_process_creation_failure_frees_init_message(self):
        self.m.create_fail=True
        self.assertEqual(self.m.call('bt_owner_probe',OWNER,1),-1)
        self.assertFalse(self.m.allocations);self.assertFalse(self.m.queue)
        self.assertEqual(self.m.word(OWNER),0)
    def test_registration_rejection_returns_idle(self):
        self.launch();self.m.reply(status=0x53)
        self.assertEqual(self.m.snapshot()[0],0)
        self.assertEqual(self.m.snapshot()[2],0x53)
        self.assertEqual(self.m.snapshot()[6],0)
    def test_ping_checks_process_without_registering_service(self):
        self.assertEqual(self.m.call('bt_owner_probe',OWNER,0),0)
        self.m.pump()
        self.assertEqual(self.m.snapshot()[4],2)
        self.assertEqual(self.m.snapshot()[6],0)
        self.assertFalse(self.m.sent)
        self.assertFalse(self.m.allocations)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(OwnerTests))
    (OUT/'verification.json').write_text(json.dumps(dict(
        passed=result.wasSuccessful(),tests=result.testsRun,hardware_verified=False,
        simulated_scheduler=True,original_native_wrappers_executed=True,
        resident_process_has_no_RAM_module_or_GUI_pointers=True
    ),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
