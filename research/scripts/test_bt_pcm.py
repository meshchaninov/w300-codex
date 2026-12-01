"""Native PCM request/restore and SCO event ABI; no phone IO or .ram output."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from test_bt_native import NativeMachine,ROOT,FLAGS,run,package,symbols,DATA,CODE,STOP,STACK,P,PID,PEER
from build_ram_loader import sha
OUT=ROOT/'build/bt-pcm-candidate'
STATE=DATA+512;OLD=DATA+256;NEW=DATA+272;REPLY=DATA+768;EVENT=DATA+1024;RESULT=DATA+1280
TAG=0x43500001
def build():
    OUT.mkdir(exist_ok=True);objects=[]
    for name in ('bt_pcm','bt_sco_event'):
        obj=OUT/(name+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
    elf=OUT/'bindings.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_pcm_request','-o',str(elf),*objects)
    blob,_=package(elf,111,0)
    return blob,symbols(elf)
class Machine(NativeMachine):
    def __init__(self,*args):
        super().__init__(*args);self.u.mem_map(0x4c04b000,4096);self.driver_fail=False;self.driver_calls=0
    def hook(self,u,address,size,data):
        if address==0x44943e84:
            self.driver_calls+=1
            self.controller_argument=u.reg_read(UC_ARM_REG_R0)
            self.driver_saved=bytes(u.mem_read(0x4c04b2ed,5))
            u.mem_write(u.reg_read(UC_ARM_REG_R1),bytes([int(self.driver_fail)]))
            u.reg_write(UC_ARM_REG_R0,1);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        if address==0x44bfe668:
            u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        if (0x44c06918<=address<0x44c06994 or 0x44938b30<=address<0x44938bcc or
            0x44c07a6c<=address<0x44c07ace or 0x44c07b90<=address<0x44c07b96):return
        return super().hook(u,address,size,data)
    def call5(self,name,a,b,c,d,e):
        u=self.u
        for reg,val in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),(a,b,c,d)):u.reg_write(reg,val)
        u.mem_write(STACK,P(e));u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(CODE+self.names[name]|1,STOP,count=20000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        r=u.reg_read(UC_ARM_REG_R0);return r if r<0x80000000 else r-0x100000000
    def reply(self,status=0,tag=TAG,length=12):
        self.u.mem_write(REPLY,P(0x3ea3)+P(tag)+bytes([status,0,0,0]))
        return self.call('bt_pcm_feed',STATE,REPLY,length)
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):
        self.m=Machine(self.blob,self.names)
        self.old=bytes([0,0,3,4,5]);self.new=bytes([2,0,0,0,0])
        self.m.u.mem_write(OLD,self.old);self.m.u.mem_write(NEW,self.new)
    def begin(self):self.assertEqual(self.m.call('bt_pcm_begin',STATE,TAG,OLD,NEW),1)
    def test_actual_PCM_wrapper_by_value(self):
        self.begin();msg=self.m.sent[-1]
        self.assertEqual(len(msg),16);self.assertEqual(msg[:13],P(0x3dff)+P(TAG)+self.new)
    def test_restore_exact_saved_bytes_with_distinct_tag(self):
        self.begin();self.m.reply();self.assertEqual(self.m.word(STATE),2)
        self.m.call('bt_pcm_stop',STATE);msg=self.m.sent[-1]
        self.assertEqual(msg[:13],P(0x3dff)+P(TAG+1)+self.old)
        self.m.reply(tag=TAG+1);self.assertEqual(self.m.word(STATE),0)
    def test_cancel_waits_for_apply_response_then_restores(self):
        self.begin();self.m.call('bt_pcm_stop',STATE);self.assertEqual(len(self.m.sent),1)
        self.m.reply();self.assertEqual(len(self.m.sent),2);self.assertEqual(self.m.word(STATE),3)
    def test_failed_apply_also_restores_and_preserves_error(self):
        self.begin();self.m.reply(status=3);self.assertEqual(self.m.word(STATE),3)
        self.m.reply(tag=TAG+1);self.assertEqual(self.m.word(STATE),0)
        self.assertEqual(self.m.word(STATE+12),3)
    def test_restore_failure_keeps_ownership_no_retry(self):
        self.begin();self.m.reply();self.m.call('bt_pcm_stop',STATE);self.m.reply(status=3,tag=TAG+1)
        self.assertEqual(self.m.word(STATE),4);self.m.call('bt_pcm_stop',STATE)
        self.assertEqual(len(self.m.sent),2)
        self.assertEqual(self.m.call('bt_pcm_begin',STATE,TAG+2,OLD,NEW),-1)
    def test_stale_and_short_responses_do_not_advance(self):
        self.begin();self.assertEqual(self.m.reply(tag=TAG+1),-1)
        self.assertEqual(self.m.reply(length=9),-1);self.assertEqual(self.m.word(STATE),1)
    def test_invalid_arguments_never_send(self):
        self.assertEqual(self.m.call('bt_pcm_begin',STATE,0xffffffff,OLD,NEW),-1)
        self.m.u.mem_write(NEW,b'\3');self.assertEqual(self.m.call('bt_pcm_request',TAG,NEW),-1)
        self.assertFalse(self.m.sent)
    def test_stock_driver_saves_configuration_before_controller_failure(self):
        self.m.driver_fail=True
        r=self.m.call(0x44938b31,int.from_bytes(self.new[:4],'little'),self.new[4])
        self.assertEqual(r,0);self.assertEqual(self.m.driver_saved,self.new)
        self.assertEqual(bytes(self.m.u.mem_read(0x4c04b2ed,5)),self.new)
    def test_all_supported_mode_labels_send_same_controller_argument(self):
        for mode in (0,1,2):
            before=self.m.driver_calls
            self.assertEqual(self.m.call(0x44938b31,mode,0),1)
            self.assertEqual(self.m.driver_calls,before+1)
            self.assertEqual(self.m.controller_argument,1)
            self.assertEqual(self.m.driver_saved,bytes([mode,0,0,0,0]))
    def test_nonzero_second_field_can_report_success_without_controller_call(self):
        for mode in (1,2):
            before=self.m.driver_calls
            self.assertEqual(self.m.call(0x44938b31,mode|0x100,0),1)
            self.assertEqual(self.m.driver_calls,before)
            self.assertEqual(bytes(self.m.u.mem_read(0x4c04b2ed,5)),bytes([mode,1,0,0,0]))
    def event(self,id=0x3e92,tag=TAG,peer=PEER,handle=0x123):
        params=struct.pack('<H',handle)+bytes(range(2,16))
        b=P(id)+P(tag)+peer+(params if id==0x3e92 else struct.pack('<HB',handle,0x13))
        b=b.ljust(32 if id==0x3e92 else 20,b'\0');self.m.u.mem_write(EVENT,b)
        return b
    def decode(self,length):return self.m.call5('bt_sco_event',EVENT,length,TAG,DATA,RESULT)
    def test_connected_event_matches_stock_decoder(self):
        b=self.event();self.assertEqual(self.decode(len(b)),0)
        self.assertEqual(self.m.call(0x44c07a6d,EVENT,DATA+1600,DATA+1608),0)
        self.assertEqual(bytes(self.m.u.mem_read(RESULT+8,6)),bytes(self.m.u.mem_read(DATA+1600,6)))
        self.assertEqual(bytes(self.m.u.mem_read(RESULT+14,16)),bytes(self.m.u.mem_read(DATA+1608,16)))
        self.assertEqual(bytes(self.m.u.mem_read(RESULT+30,2)),b'\x23\x01')
    def test_disconnected_event_matches_stock_decoder(self):
        b=self.event(id=0x3e96);self.assertEqual(self.decode(len(b)),0)
        self.assertEqual(self.m.call(0x44c07ab1,EVENT,DATA+1600,DATA+1608,DATA+1610),0)
        self.assertEqual(bytes(self.m.u.mem_read(RESULT+30,3)),bytes(self.m.u.mem_read(DATA+1608,3)))
    def test_failed_creation_without_handle_is_not_lost(self):
        b=self.event(id=0x3e96,handle=0xffff)
        self.assertEqual(self.decode(len(b)),0)
        self.assertEqual(bytes(self.m.u.mem_read(RESULT+30,3)),b'\xff\xff\x13')
        invalid=bytearray(b);invalid[16]=0;self.m.u.mem_write(EVENT,bytes(invalid))
        self.assertEqual(self.decode(len(b)),-1)
    def test_unrelated_peer_tag_size_handle_rejected(self):
        for kw in ({'peer':b'abcdef'},{'tag':TAG+1},{'handle':0xffff},{'id':0x3ec8}):
            b=self.event(**kw);self.assertEqual(self.decode(len(b)),-1)
        b=self.event();self.assertEqual(self.decode(len(b)-1),-1)
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    names=('native/ram/bt_pcm.h','native/ram/bt_pcm.c','native/ram/bt_sco_event.h','native/ram/bt_sco_event.c','scripts/test_bt_pcm.py')
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,
            'resident_linked':False,'SCO_audio_route_implemented':False,
            'stock_code_executed':['PCM request wrapper','PCM driver configuration write','SCO event decoders'],
            'mocked':['OSE allocation/send','Bluetooth controller call','logging'],
            'sources':{n:sha((ROOT/n).read_bytes()) for n in names}}
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
