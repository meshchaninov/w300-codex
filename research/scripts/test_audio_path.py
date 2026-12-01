"""AUC request ABI/lifetime tests plus stock endpoint admission. No phone IO."""
import json,struct,unittest,hashlib
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_SP
from test_bt_native import NativeMachine,ROOT,FLAGS,run,package,symbols,DATA,STOP,STACK,PID,P
OUT=ROOT/'build/audio-path-candidate'
TAG=0x43410001;PATH=DATA+512;CONF=DATA+256

def build():
    OUT.mkdir(exist_ok=True)
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/audio_path.c'),'-o',str(OUT/'path.o'))
    elf=OUT/'path.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','audio_path_open','-o',str(elf),str(OUT/'path.o'))
    blob,_=package(elf,108,0)
    return blob,symbols(elf) # Deliberately no uploadable .ram file.

class AudioMachine(NativeMachine):
    def __init__(self,blob,names):
        super().__init__(blob,names)
        self.u.mem_write(0x4c0ba0bc,P(PID))
        self.u.mem_map(0x4c049000,4096)
        self.routes=[];self.admission=1
    def hook(self,u,address,size,extra):
        ret=None
        if address==0x44ca3be8:ret=0x8888
        elif address==0x448fc314:ret=self.admission
        elif address in (0x448fcc38,0x44bfe668):ret=0
        elif address==0x448fc484:ret=1
        elif address==0x448fcef0:
            self.routes.append(tuple(u.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1)))
            ret=0xffffffff # Stop before hardware channel allocation.
        if ret is not None:
            u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        if 0x44c02440<=address<0x44c0265c or 0x448fb644<=address<0x448fb91c:return
        return super().hook(u,address,size,extra)
    def config(self,source=-3,sink=-2,gain=-12):
        self.u.mem_write(CONF,struct.pack('<6i',0,source,sink,0,0,gain))
    def reply(self,id=0x3c8f,status=0,tag=TAG,descriptor=b'\x21\x00\x01\xff\x02\xff',length=24):
        b=bytearray(24);struct.pack_into('<II',b,0,id,tag);b[8]=status;b[15:21]=descriptor
        self.u.mem_write(DATA+768,bytes(b))
        return self.call('audio_path_feed',PATH,DATA+768,length)
    def route(self,source,sink,bluetooth=False):
        u=self.u
        u.mem_write(0x4c0495c2,b'\x01') # Existing audio environment; no power transitions.
        u.mem_write(0x4c0495db,bytes([int(bluetooth)]))
        for r,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),(0,source&0xffffffff,sink&0xffffffff,0)):
            u.reg_write(r,v)
        u.mem_write(STACK,struct.pack('<5I',0,0,DATA+900,TAG,PID))
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(0x448fb645,STOP,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        return u.reg_read(UC_ARM_REG_R0)

class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):self.m=AudioMachine(self.blob,self.names);self.m.config()
    def begin(self):self.assertEqual(self.m.call('audio_path_begin',PATH,TAG,CONF),1)
    def test_async_open_six_scalar_fields_and_tag(self):
        self.begin();msg=self.m.sent.pop()
        self.assertEqual(len(msg),24);self.assertEqual(msg[:8],P(0x3c58)+P(TAG))
        self.assertEqual(msg[9:15],bytes([0,253,254,0,0,244]))
    def test_owned_descriptor_roundtrip_close(self):
        self.begin();self.assertEqual(self.m.reply(),0)
        self.assertEqual(self.m.word(PATH),2)
        self.assertEqual(self.m.call('audio_path_stop',PATH),1)
        self.assertEqual(self.m.sent[-1][9:15],b'\x21\x00\x01\xff\x02\xff')
        self.assertEqual(self.m.sent[-1][:8],P(0x3c59)+P(TAG))
        self.m.reply(0x3c90);self.assertEqual(self.m.word(PATH),0)
        self.assertEqual(bytes(self.m.u.mem_read(PATH+16,6)),bytes(6))
    def test_cancel_pending_open_closes_late_descriptor(self):
        self.begin();self.m.call('audio_path_stop',PATH)
        self.assertEqual(len(self.m.sent),1)
        self.assertEqual(self.m.reply(),1);self.assertEqual(self.m.word(PATH),3)
        self.m.reply(0x3c90);self.assertEqual(self.m.word(PATH),0)
    def test_stale_and_short_responses_cannot_change_ownership(self):
        self.begin()
        self.assertEqual(self.m.reply(tag=TAG-1),-1)
        self.assertEqual(self.m.reply(length=20),-1)
        self.assertEqual(self.m.word(PATH),1);self.assertEqual(len(self.m.sent),1)
    def test_open_rejection_has_no_close_request(self):
        self.begin();self.m.reply(status=6);self.m.call('audio_path_stop',PATH)
        self.assertEqual(self.m.word(PATH),0);self.assertEqual(len(self.m.sent),1)
    def test_close_failure_retains_handle_without_retry(self):
        self.begin();self.m.reply();self.m.call('audio_path_stop',PATH);self.m.reply(0x3c90,status=6)
        self.assertEqual(self.m.word(PATH),4)
        self.m.call('audio_path_stop',PATH);self.assertEqual(len(self.m.sent),2)
        self.assertEqual(self.m.u.mem_read(PATH+16,1),b'\x21')
    def test_invalid_config_never_sends(self):
        for source,sink,gain in [(-3,-4,-12),(7,-2,-12),(-3,5,-12),(-3,-2,7)]:
            self.m.config(source,sink,gain)
            self.assertEqual(self.m.call('audio_path_open',TAG,CONF),-1)
        self.assertFalse(self.m.sent)
    def test_stock_rejects_direct_BT_sink_before_allocator(self):
        self.assertEqual(self.m.route(-3,-4),6);self.assertFalse(self.m.routes)
    def test_stock_BT_mode_replaces_both_local_endpoint_ids(self):
        self.m.route(-3,-2,bluetooth=True)
        self.assertEqual(self.m.routes,[(0xfffffffc,0xfffffffc)])
    def test_stock_local_mode_keeps_both_local_endpoint_ids(self):
        self.m.route(-3,-2)
        self.assertEqual(self.m.routes,[(0xfffffffd,0xfffffffe)])

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(AudioTests))
    sources=['native/ram/audio_path.c','native/ram/audio_path.h','scripts/test_audio_path.py']
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,
        'async_open':'0x44c02441','async_close':'0x44c02595','request_ids':['0x3c58','0x3c59'],
        'response_ids':['0x3c8f','0x3c90'],'process_PID_address':'0x4c0ba0bc',
        'SCO_route_implemented':False,'mocked':['OSE allocation/send/current process','audio admission','DSP allocation'],
        'sources':{s:hashlib.sha256((ROOT/s).read_bytes()).hexdigest() for s in sources}}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
