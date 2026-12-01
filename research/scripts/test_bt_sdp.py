"""Execute actual R4EA031 SDP wrapper, type mapper and length decoder.

No handset access or upload image. OSE allocation/send mocked. Publication,
RFCOMM, SCO and audio are not established by these tests.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_native import NativeMachine,ROOT,FLAGS,run,package,symbols,DATA,P,TAG,RAW,EXPECTED
from build_ram_loader import sha
OUT=ROOT/'build/bt-sdp-candidate'
STATE=DATA+256; VALUE=DATA+1024; ATTR=DATA+64; TYPE=DATA+68; LENGTH=DATA+72
HANDLE=0x12345678
EXPECTED_VALUES=(
    (4,bytes.fromhex('350c350319010035051900030809')),
    (5,bytes.fromhex('3503191002')),
    (9,bytes.fromhex('3508350619111e090105')),
    (0x311,bytes.fromhex('090000')),
    (0x100,b'\x25\x0bCodex W300i'),
    (1,bytes.fromhex('350619111e191203')),
)
def build():
    assert sha(RAW)==EXPECTED
    OUT.mkdir(exist_ok=True)
    objects=[];elf=OUT/'sdp.elf'
    for name in ('bt_sdp','bt_hf_record','bt_native','bt_service'):
        obj=OUT/(name+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','bt_sdp_set_hf','-o',str(elf),*objects)
    blob,_=package(elf,112,0)
    return blob,symbols(elf)
class Machine(NativeMachine):
    def hook(self,u,address,size,data):
        if 0x4494fa08<=address<0x4494fa3a:return
        if address==0x44a3e23c:
            value=u.reg_read(UC_ARM_REG_R3);descriptor=self.word(u.reg_read(UC_ARM_REG_SP))
            self.stock_uuid=bytes(u.mem_read(self.word(value+4),2))
            self.stock_descriptor=bytes(u.mem_read(descriptor,4))
            u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
        if (0x44c07cd0<=address<0x44c07e40 or
            0x44950528<=address<0x449505a0 or
            0x44a3e444<=address<0x44a3e4c0):return
        super().hook(u,address,size,data)
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):
        self.m=Machine(self.blob,self.names)
        self.m.u.mem_write(STATE,struct.pack('<8I',2,TAG,HANDLE,0,0,0,0,9))
    def test_all_attributes_through_stock_type_and_length_decoders(self):
        for index,(attribute,wire) in enumerate(EXPECTED_VALUES):
            self.assertEqual(self.m.call('bt_hf_attribute',index,9,ATTR,VALUE),0)
            self.assertEqual(int.from_bytes(self.m.u.mem_read(ATTR,2),'little'),attribute)
            value=bytes(self.m.u.mem_read(VALUE,1501))
            self.assertEqual(self.m.call(0x44950529,value[0],TYPE),1)
            native_type=self.m.u.mem_read(TYPE,1)[0]
            self.m.u.mem_write(LENGTH,P(0))
            self.m.call(0x44a3e445,native_type,VALUE+1,LENGTH)
            length=self.m.word(LENGTH)
            self.assertEqual(bytes([native_type])+value[1:1+length],wire)
            self.assertEqual(value[1+length:],bytes(1500-length))
    def test_actual_requests_use_descriptor_nodes_and_scalar_attributes(self):
        for index,attribute in enumerate((4,4,5,9,0x311,0x100,1,1)):
            self.assertEqual(self.m.call('bt_sdp_set_hf',STATE,TAG+index,index),1)
            msg=self.m.sent[-1]
            descriptor=index not in (4,5)
            self.assertEqual(len(msg),1536 if descriptor else 1516)
            self.assertEqual(msg[:14],struct.pack('<IIIH',0x3e24 if descriptor else 0x3e22,TAG+index,HANDLE,attribute))
            if descriptor:
                uuid=(0x100,3,0x1002,0x111e,0,0,0x111e,0x1203)[index]
                self.assertEqual(msg[14:17],bytes([11,uuid&255,uuid>>8]))
                size=2 if index==1 else 3 if index==3 else 0
                self.assertEqual(msg[32:36],bytes([bool(size),0,size,0]))
                if index==1:self.assertEqual(msg[36:38],bytes([8,9]))
                if index==3:self.assertEqual(msg[36:39],bytes([9,5,1]))
            else:
                self.m.call('bt_hf_attribute',3 if index==4 else 4,9,ATTR,VALUE)
                self.assertEqual(msg[14:1515],bytes(self.m.u.mem_read(VALUE,1501)))
    def test_uuid_byte_order_matches_original_firmware_constructor(self):
        # Execute the original descriptor constructor, not a mirrored encoder.
        self.m.u.mem_write(VALUE,bytes(32))
        self.m.call(0x4494fa09,VALUE,HANDLE,1,0x111e)
        self.m.call('bt_sdp_set_hf',STATE,TAG,6)
        self.assertEqual(self.m.sent[-1][15:17],self.m.stock_uuid)
        self.assertEqual(self.m.stock_uuid,bytes.fromhex('1e11'))
        self.assertEqual(self.m.stock_descriptor,bytes(4))
    def test_remove_defaults_uses_only_owned_handle_and_known_attributes(self):
        for i,attribute in enumerate((1,4,5)):
            self.assertEqual(self.m.call('bt_sdp_remove_default',STATE,TAG+8+i,i),1)
            self.assertEqual(self.m.sent[-1][:14],struct.pack('<IIIH',0x3e23,TAG+8+i,HANDLE,attribute))
            self.assertEqual(len(self.m.sent[-1]),16)
        count=len(self.m.sent)
        self.assertEqual(self.m.call('bt_sdp_remove_default',STATE,TAG,4),-1)
        self.m.u.mem_write(STATE+8,P(0))
        self.assertEqual(self.m.call('bt_sdp_remove_default',STATE,TAG,0),-1)
        self.assertEqual(len(self.m.sent),count)
            # The final byte is native OSE alignment padding, not SDP data.
    def test_no_owned_service_no_mutation(self):
        for offset,value in ((0,0),(0,1),(8,0),(8,0xffffffff),(12,1),(28,0),(28,31),(28,265)):
            self.setUp();self.m.u.mem_write(STATE+offset,P(value))
            self.assertEqual(self.m.call('bt_sdp_set_hf',STATE,TAG,0),-1)
            self.assertFalse(self.m.sent)
    def test_bad_tag_index_and_firmware_never_send(self):
        self.assertEqual(self.m.call('bt_sdp_set_hf',STATE,0,0),-1)
        self.assertEqual(self.m.call('bt_sdp_set_hf',STATE,TAG,8),-1)
        self.m.u.mem_write(0x44c07e00,P(0))
        self.assertEqual(self.m.call('bt_sdp_set_hf',STATE,TAG,0),-2)
        self.assertFalse(self.m.sent)
    def test_exact_response_id_tag_length_and_status(self):
        for signal,tag,size,status,expected in (
            (0x3ec3,TAG,12,0,0),(0x3ec3,TAG,12,3,3),
            (0x3ec3,TAG+1,12,0,-1),(0x3ec8,TAG,12,0,-1),
            (0x3ec3,TAG,9,0,-1),(0x3ec3,TAG,16,0,-1)):
            self.m.u.mem_write(VALUE,struct.pack('<III',signal,tag,status))
            self.assertEqual(self.m.call('bt_sdp_response',VALUE,size,TAG),expected)
class Lifecycle(Tests):
    def start(self):
        self.m.u.mem_write(STATE,bytes(60))
        self.assertEqual(self.m.call('bt_hf_record_begin',STATE,TAG,0,1),1)
    def feed(self,signal,tag,status=0,handle=HANDLE,role=33):
        if signal==0x3ec3 and TAG<=tag<TAG+8 and tag-TAG not in (4,5):signal=0x3ec5
        b=struct.pack('<III',signal,tag,status)
        if signal==0x3ec8:b+=struct.pack('<IBBBB',handle,role,0,9,0)
        self.m.u.mem_write(VALUE,b)
        return self.m.call('bt_hf_record_feed',STATE,VALUE,len(b))
    def allocated(self):
        self.assertEqual(self.feed(0x3ec8,TAG+12),1)
        if self.phase()==6:
            for i in range(3):self.assertEqual(self.feed(0x3ec4,TAG+8+i),1)
    def phase(self):return self.m.word(STATE+32)
    def test_publish_six_attributes_then_remove_owned_record(self):
        self.start();self.allocated()
        for i in range(8):
            self.assertEqual(self.phase(),2)
            self.assertEqual(self.feed(0x3ec3,TAG+i),1 if i<7 else 0)
        self.assertEqual(self.phase(),3)
        self.assertEqual(self.m.call('bt_hf_record_releasable',STATE),0)
        self.assertEqual(self.m.call('bt_hf_record_stop',STATE),1)
        self.assertEqual(self.m.sent[-1],struct.pack('<4I',0x3e1b,TAG+12,33,HANDLE))
        self.assertEqual(self.feed(0x3ec9,TAG+12),0)
        self.assertEqual(self.m.call('bt_hf_record_releasable',STATE),1)
    def test_cancel_during_attribute_waits_then_removes(self):
        self.start();self.allocated();count=len(self.m.sent)
        self.m.call('bt_hf_record_stop',STATE)
        self.assertEqual(len(self.m.sent),count)
        self.assertEqual(self.feed(0x3ec3,TAG),1)
        self.assertEqual(self.phase(),4)
        self.assertEqual(len(self.m.sent),count+1)
    def test_every_attribute_error_removes_without_publishing(self):
        for failed in range(8):
            self.setUp();self.start();self.allocated()
            for i in range(failed):self.feed(0x3ec3,TAG+i)
            self.assertEqual(self.feed(0x3ec3,TAG+failed,3),1)
            self.assertEqual(self.phase(),4)
            self.assertEqual(self.m.word(STATE+48),3)
            self.feed(0x3ec9,TAG+12)
            self.assertEqual(self.phase(),0)
    def test_timeout_pins_until_late_reply_and_removal(self):
        self.start();self.allocated();count=len(self.m.sent)
        self.m.call('bt_hf_record_tick',STATE,5000)
        self.assertEqual(self.phase(),2)
        self.assertEqual(self.m.word(STATE+56),1)
        self.assertEqual(self.m.call('bt_hf_record_releasable',STATE),0)
        self.assertEqual(len(self.m.sent),count)
        self.feed(0x3ec3,TAG);self.feed(0x3ec9,TAG+12)
        self.assertEqual(self.m.call('bt_hf_record_releasable',STATE),1)
    def test_cancel_allocation_and_removal_failure_keep_ownership(self):
        self.start();self.m.call('bt_hf_record_stop',STATE);self.allocated()
        self.assertEqual(self.phase(),4)
        self.assertEqual(self.feed(0x3ec9,TAG+12,3),-1)
        self.assertEqual(self.phase(),5)
        self.assertEqual(self.m.word(STATE+8),HANDLE)
        self.assertEqual(self.m.call('bt_hf_record_releasable',STATE),0)
    def test_stale_attribute_and_unready_transport_do_not_advance(self):
        self.m.u.mem_write(STATE,bytes(60))
        self.assertEqual(self.m.call('bt_hf_record_begin',STATE,TAG,0,0),-1)
        self.assertFalse(self.m.sent)
        self.start();self.allocated();count=len(self.m.sent)
        self.assertEqual(self.feed(0x3ec3,TAG+1),-1)
        self.assertEqual(len(self.m.sent),count)
        self.assertEqual(self.phase(),2)
if __name__=='__main__':
    # Lifecycle inherits test helpers; load just its additional methods once.
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    suite.addTests(Lifecycle(name) for name in Lifecycle.__dict__ if name.startswith('test_'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    files=('native/ram/bt_sdp.c','native/ram/bt_sdp.h','native/ram/bt_hf_record.c',
           'native/ram/bt_hf_record.h','native/ram/bt_native.c','native/ram/bt_service.c','scripts/test_bt_sdp.py')
    report=dict(passed=result.wasSuccessful(),tests=result.testsRun,MAIN_sha256=EXPECTED,
                stock_executed=['SR_ATTRIBUTE_SET wrapper','SDP type mapper','SDP value length decoder'],
                mocked=['OSE allocation/send'],hardware_executed=False,resident_linked=False,
                HFP_published=False,SCO_connected=False,
                sources={p:sha((ROOT/p).read_bytes()) for p in files})
    (OUT/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
