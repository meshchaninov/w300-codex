"""Run new ARM bindings THROUGH the original firmware request wrappers.

Only OSE signal allocation/send are mocked. No phone/USB/radio access; no
claim that successful marshalling means registration or audio succeeded.
No executable RAM upload package is produced.
"""
import hashlib
import json
import struct
import unittest
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
from build_ram_loader import ROOT, FLAGS, run, package, symbols

OUT=ROOT/'build/bt-native-candidate'
BASE=0x44140000
RAW=(ROOT/'build/main.raw').read_bytes()
EXPECTED='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
CODE=0x200000
DATA=0x100000
STOP=0x110000
STACK=0x10e000
PID=0x1234
TAG=0x43445801
PEER=bytes.fromhex('112233445566') # synthetic, not a saved pairing
P=lambda x:struct.pack('<I',x)

def build():
    assert hashlib.sha256(RAW).hexdigest()==EXPECTED
    OUT.mkdir(exist_ok=True)
    objects=[]
    for stem in ('bt_native','bt_service'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    elf=OUT/'bindings.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','bt_native_matches','-o',str(elf),*objects)
    # Reuse relocation validation, but intentionally don't save a .ram file.
    b,_=package(elf,105,0)
    return b,symbols(elf)

class NativeMachine:
    def __init__(self,package_bytes,names):
        self.names=names
        self.u=u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
        u.mem_map(BASE,(len(RAW)+4095)&~4095)
        u.mem_write(BASE,RAW);u.mem_protect(BASE,(len(RAW)+4095)&~4095,UC_PROT_READ|UC_PROT_EXEC)
        u.mem_map(DATA,0x11000);u.mem_map(CODE,0x10000)
        _,_,size,_,count,_,_,_=struct.unpack_from('<8I',package_bytes)
        image=bytearray(package_bytes[32:32+size])
        for i in range(count):
            off=struct.unpack_from('<I',package_bytes,32+size+i*4)[0]
            struct.pack_into('<I',image,off,struct.unpack_from('<I',image,off)[0]+CODE)
        u.mem_write(CODE,bytes(image))
        u.mem_map(0x4c0ba000,0x1000);u.mem_write(0x4c0ba03c,P(PID))
        u.mem_write(DATA,PEER)
        self.sent=[];self.allocations={};self.next=0x104000;self.trace=[]
        u.hook_add(UC_HOOK_CODE,self.hook)
    def word(self,address):return struct.unpack('<I',self.u.mem_read(address,4))[0]
    def hook(self,u,address,size,_):
        self.trace.append(address)
        if address==0x44c9db54:
            length=u.reg_read(UC_ARM_REG_R0);signal=u.reg_read(UC_ARM_REG_R1)
            assert 8<=length<=2048
            ptr=self.next;self.next+=(length+31)&~31
            self.allocations[ptr]=length
            u.mem_write(ptr,P(signal)+bytes([0xa5])*(length-4))
            u.reg_write(UC_ARM_REG_R0,ptr);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        elif address in (0x44c9db5c,0x44c991a0):
            ptrptr=u.reg_read(UC_ARM_REG_R0);pid=u.reg_read(UC_ARM_REG_R1)
            if address==0x44c991a0:
                assert pid==0x888 and u.reg_read(UC_ARM_REG_R2)==PID
                self.delegated_owner=pid
            else:assert pid==PID
            ptr=self.word(ptrptr);length=self.allocations.pop(ptr)
            self.sent.append(bytes(u.mem_read(ptr,length)));u.mem_write(ptrptr,P(0))
            u.reg_write(UC_ARM_REG_R0,0);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        elif address in (0x44ca3be0,0x44911470):
            raise AssertionError('Entered a blocking wait or firmware assertion')
        elif BASE<=address<BASE+len(RAW):
            assert (0x44c06398<=address<0x44c065d8 or
                    0x44c077e0<=address<0x44c078c4 or
                    0x44c4751c<=address<0x44c4752c),hex(address)
    def call(self,name,*args):
        u=self.u
        for reg,val in zip(REGS,(*args,0,0,0,0)[:4]):u.reg_write(reg,val)
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        entry=CODE+self.names[name] if isinstance(name,str) else name
        u.emu_start(entry|1,STOP,count=20000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        r=u.reg_read(UC_ARM_REG_R0)
        return r if r<0x80000000 else r-0x100000000

class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):self.m=NativeMachine(self.blob,self.names)
    def test_register_uses_actual_wrapper_and_initialized_union(self):
        self.assertEqual(self.m.call('bt_service_register',TAG,0),1)
        request=self.m.sent.pop()
        self.assertEqual(len(request),324)
        self.assertEqual(request[:8],struct.pack('<II',0x3e1a,TAG))
        self.assertEqual(request[8:],bytes([33,2,0])+bytes(313))
        self.assertIn(0x44c077e0,self.m.trace)
        self.assertIn(0x44c4751c,self.m.trace)
    def test_channel_limit_and_zero_tag_do_not_send(self):
        for tag,ch in ((TAG,31),(0,1)):
            self.assertEqual(self.m.call('bt_service_register',tag,ch),-1)
        self.assertFalse(self.m.sent)
    def test_deregister_only_supplied_owned_handle(self):
        self.assertEqual(self.m.call('bt_service_deregister',TAG,0x76543210),1)
        self.assertEqual(self.m.sent.pop(),struct.pack('<4I',0x3e1b,TAG,33,0x76543210))
        for handle in (0,0xffffffff):self.assertEqual(self.m.call('bt_service_deregister',TAG,handle),-1)
        self.assertFalse(self.m.sent)
    def test_connect_defaults_and_peer(self):
        self.assertEqual(self.m.call('bt_sync_connect',TAG,0x123,DATA),1)
        request=self.m.sent.pop()
        expected=bytearray(RAW[0x443ceb94-BASE:0x443cebac-BASE])
        expected[:8]=struct.pack('<H',0x123)+PEER
        self.assertEqual(request,struct.pack('<II',0x3df1,TAG)+expected)
    def test_rfcomm_disconnect_uses_owned_connection_and_actual_async_wrapper(self):
        self.assertEqual(self.m.call('bt_connection_disconnect',TAG,0x220001),1)
        self.assertEqual(self.m.sent.pop(),struct.pack('<III',0x3df3,TAG,0x220001))
        self.assertIn(0x44c06408,self.m.trace)
        for ref in (0,0xffff,0x210001,0xffffffff):
            self.assertEqual(self.m.call('bt_connection_disconnect',TAG,ref),-1)
        self.assertFalse(self.m.sent)
    def test_new_link_by_address_retains_stock_ffff_selector(self):
        self.assertEqual(self.m.call('bt_sync_connect',TAG,0xffff,DATA),1)
        request=self.m.sent.pop()
        expected=bytearray(RAW[0x443ceb94-BASE:0x443cebac-BASE])
        expected[2:8]=PEER
        self.assertEqual(request,struct.pack('<II',0x3df1,TAG)+expected)
    def test_accept_actual_five_argument_abi(self):
        self.assertEqual(self.m.call('bt_sync_accept',TAG,0x123,DATA),1)
        request=self.m.sent.pop()
        self.assertEqual(len(request),40)
        self.assertEqual(request[:9],struct.pack('<II',0x3e1d,TAG)+b'\1')
        self.assertEqual(request[12:20],struct.pack('<H',0x123)+PEER)
        self.assertEqual(request[36],0)
    def test_delegated_accept_matches_original_request_and_targets_resident_owner(self):
        self.assertEqual(self.m.call('bt_sync_accept',TAG,0xffff,DATA),1)
        original=self.m.sent.pop()
        self.assertEqual(self.m.call('bt_sync_accept_as',TAG,DATA,0x888),1)
        delegated=self.m.sent.pop();self.assertEqual(len(delegated),40)
        for start,end in ((0,9),(12,37)):self.assertEqual(delegated[start:end],original[start:end])
        self.assertEqual(delegated[9:12]+delegated[37:],bytes(6))
        self.assertEqual(self.m.delegated_owner,0x888)
        self.assertEqual(self.m.call('bt_sync_accept_as',TAG,DATA,0),-1)
        self.assertFalse(self.m.sent)
    def test_disconnect_passes_address_by_value(self):
        self.assertEqual(self.m.call('bt_sync_disconnect',TAG,DATA),1)
        request=self.m.sent.pop()
        self.assertEqual(request[:15],struct.pack('<II',0x3df4,TAG)+PEER+b'\x13')
    def test_reject_invalid_handle_address_and_firmware(self):
        self.assertEqual(self.m.call('bt_sync_connect',TAG,0xfffe,DATA),-1)
        self.m.u.mem_write(DATA,bytes(6))
        self.assertEqual(self.m.call('bt_sync_accept',TAG,1,DATA),-1)
        self.m.u.mem_write(DATA,b'\xff'*6)
        self.assertEqual(self.m.call('bt_sync_disconnect',TAG,DATA),-1)
        self.m.u.mem_write(0x44c07850,P(0)) # emulator corruption only
        self.assertEqual(self.m.call('bt_service_register',TAG,0),-2)
        self.assertFalse(self.m.sent)
    def test_response_layout_compared_to_stock_decoder(self):
        response=struct.pack('<IIIIBBBB',0x3ec8,TAG,0,0x76543210,33,0,9,0)
        self.m.u.mem_write(DATA,response)
        self.assertEqual(self.m.call('bt_service_response',DATA,len(response),TAG,DATA+128),0)
        self.assertEqual(self.m.call(0x44c07858,DATA,DATA+64,DATA+68),0)
        self.assertEqual(self.m.word(DATA+128+12),self.m.word(DATA+64))
        self.assertEqual(bytes(self.m.u.mem_read(DATA+128+16,1)),bytes(self.m.u.mem_read(DATA+68,1)))
        self.assertEqual(bytes(self.m.u.mem_read(DATA+128+17,1)),bytes(self.m.u.mem_read(DATA+70,1)))
    def test_truncated_unrelated_and_stale_response_rejected(self):
        self.m.u.mem_write(DATA,struct.pack('<II',0x3ec8,TAG)+bytes(12))
        for length,tag in ((8,TAG),(19,TAG),(20,TAG+1)):
            self.assertEqual(self.m.call('bt_service_response',DATA,length,tag,DATA+128),-1)
        self.m.u.mem_write(DATA,P(0x3e92))
        self.assertEqual(self.m.call('bt_service_response',DATA,20,TAG,DATA+128),-1)

    def service_start(self):
        self.state=DATA+256
        self.assertEqual(self.m.call('bt_service_begin',self.state,TAG,0),1)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)

    def response(self,signal=0x3ec8,tag=TAG,status=0,handle=0x76543210,role=33):
        b=struct.pack('<IIIIBBBB',signal,tag,status,handle,role,0,9,0)
        self.m.u.mem_write(DATA+64,b)
        return self.m.call('bt_service_feed',self.state,DATA+64,len(b))

    def test_stop_before_register_ack_drains_late_success(self):
        self.service_start()
        self.assertEqual(self.m.call('bt_service_stop',self.state),1)
        self.assertEqual(len(self.m.sent),1)
        self.assertEqual(self.response(),1)
        self.assertEqual(self.m.word(self.state),3) # removing
        self.assertEqual(self.m.sent[-1],struct.pack('<4I',0x3e1b,TAG,33,0x76543210))
        self.assertEqual(self.response(signal=0x3ec9),0)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),1)

    def test_timeout_keeps_module_pinned_until_actual_removal(self):
        self.service_start()
        self.m.call('bt_service_tick',self.state,0xffffffff)
        self.assertEqual(self.m.word(self.state+16),1) # timed_out
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)
        self.response()
        self.m.call('bt_service_tick',self.state,5000)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)
        self.response(signal=0x3ec9)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),1)

    def test_remove_failure_preserves_handle_for_retry(self):
        self.service_start();self.response()
        self.m.call('bt_service_stop',self.state)
        self.assertEqual(self.response(signal=0x3ec9,status=3),-1)
        self.assertEqual(self.m.word(self.state+8),0x76543210)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)
        self.m.call('bt_service_stop',self.state)
        self.response(signal=0x3ec9)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),1)

    def test_registration_failure_and_stale_response(self):
        self.service_start()
        self.assertEqual(self.response(tag=TAG+1),-1)
        self.assertEqual(self.m.word(self.state),1)
        self.assertEqual(self.response(status=0x53),0)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),1)
        self.assertEqual(len(self.m.sent),1)

    def test_wrong_role_never_deregisters_foreign_handle(self):
        self.service_start()
        self.assertEqual(self.response(role=5),-1)
        self.m.call('bt_service_stop',self.state)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)
        self.assertEqual(len(self.m.sent),1)

    def test_allocated_service_is_not_auto_connected_or_headset(self):
        self.service_start();self.response()
        self.assertEqual(self.m.word(self.state),2)
        self.assertEqual(self.m.call('bt_service_begin',self.state,TAG+1,0),-1)
        self.m.call('bt_service_tick',self.state,50000)
        self.assertEqual(len(self.m.sent),1)
        self.assertEqual(self.m.call('bt_service_releasable',self.state),0)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(NativeTests))
    (OUT/'verification.json').write_text(json.dumps(dict(
        passed=result.wasSuccessful(),tests=result.testsRun,MAIN_sha256=EXPECTED,
        actual_firmware_wrappers_executed=True,mocked=['OSE allocation','OSE send','Bluetooth process ID'],
        phone_loaded=False,radio_service_registered=False,SCO_audio_verified=False,
        scope='ARM bindings and firmware message marshalling; not Bluetooth task execution'
    ),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
