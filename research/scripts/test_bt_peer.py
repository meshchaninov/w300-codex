"""Peer ownership parser exercised with stock indication producers/decoders."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
from test_bt_native import NativeMachine,ROOT,FLAGS,run,package,symbols,DATA,CODE,STOP,STACK,P,PID,PEER,REGS
from build_ram_loader import sha
OUT=ROOT/'build/bt-peer-candidate';STATE=DATA+256;EVENT=DATA+512;PAYLOAD=DATA+768
TAG=0x43400016;SERVICE=0x456789;CONNECTION=0x220001

def build():
    OUT.mkdir(exist_ok=True);obj=OUT/'peer.o';elf=OUT/'peer.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/bt_peer.c'),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_peer_feed','-o',str(elf),str(obj))
    blob,_=package(elf,120,0);return blob,symbols(elf)
class Machine(NativeMachine):
    def __init__(self,*args):
        super().__init__(*args);self.u.mem_map(0x4c022000,4096)
    def hook(self,u,a,size,data):
        if (0x44949d48<=a<0x44949d96 or 0x4494a394<=a<0x4494a3ea or
            0x44c07a5c<=a<0x44c07a6c or 0x44c07aa8<=a<0x44c07ab0 or 0x44c07a22<=a<0x44c07a28):return
        super().hook(u,a,size,data)
    def feed(self,b,tag=TAG,service=SERVICE):
        u=self.u;u.mem_write(EVENT,b)
        for r,v in zip(REGS,(STATE,EVENT,len(b),tag)):u.reg_write(r,v)
        u.mem_write(STACK,P(service));u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(CODE+self.names['bt_peer_feed']|1,STOP,count=1000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        from unicorn.arm_const import UC_ARM_REG_R0
        result=u.reg_read(UC_ARM_REG_R0);return result if result<0x80000000 else result-0x100000000
    def incoming(self,peer=PEER,connection=CONNECTION,service=SERVICE,kind=33):
        payload=P(service)+P(connection)+peer+bytes([7,kind])+b'ignored!'
        self.u.mem_write(PAYLOAD,payload)
        self.call(0x44949d49,TAG,PID,PAYLOAD)
        return self.sent.pop()
    def close(self,connection=CONNECTION):
        self.call(0x4494a395,TAG,PID,connection,0x13);return self.sent.pop()
    def state(self):return bytes(self.u.mem_read(STATE,20))
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):self.m=Machine(self.blob,self.names)
    def test_actual_producer_and_stock_open_decoder(self):
        m=self.m;b=m.incoming();self.assertEqual(m.feed(b),1)
        self.assertEqual(m.state(),struct.pack('<III',CONNECTION,1,0)+PEER+b'\7\0')
        m.call(0x44c07a5d,EVENT,PAYLOAD)
        self.assertEqual(bytes(m.u.mem_read(PAYLOAD,24)),b[8:])
        self.assertEqual(m.feed(b),0);self.assertEqual(m.word(STATE+4),1)
    def test_actual_close_matches_stock_decoder(self):
        m=self.m;m.feed(m.incoming());b=m.close();self.assertEqual(m.feed(b),1)
        m.call(0x44c07aa9,EVENT,PAYLOAD,PAYLOAD+4)
        self.assertEqual(m.word(PAYLOAD),CONNECTION)
        self.assertEqual(bytes(m.u.mem_read(PAYLOAD+4,1)),b'\x13')
        self.assertEqual(m.state(),struct.pack('<III',0,1,1)+PEER+b'\7\x13')
        self.assertEqual(m.feed(b),-1)
    def test_foreign_close_cannot_clear_owner(self):
        m=self.m;m.feed(m.incoming());before=m.state()
        self.assertEqual(m.feed(m.close(CONNECTION+1)),-1);self.assertEqual(m.state(),before)
    def test_second_peer_cannot_replace_owner(self):
        m=self.m;m.feed(m.incoming());before=m.state()
        for kw in ({'peer':b'abcdef'},{'connection':CONNECTION+1}):
            self.assertEqual(m.feed(m.incoming(**kw)),-1);self.assertEqual(m.state(),before)
    def test_tag_service_type_prefix_address_and_size_checks(self):
        m=self.m
        for kw in ({'service':SERVICE+1},{'kind':32},{'connection':0x230001},{'peer':bytes(6)},{'peer':b'\xff'*6}):
            self.assertEqual(m.feed(m.incoming(**kw)),-1)
        b=m.incoming()
        for altered in (b[:31],b+b'\0',P(0x3e92)+b[4:]):self.assertEqual(m.feed(altered),-1)
        self.assertEqual(m.feed(b,tag=TAG+1),-1);self.assertEqual(m.state(),bytes(20))
    def test_reconnect_after_close(self):
        m=self.m;m.feed(m.incoming());m.feed(m.close());self.assertEqual(m.feed(m.incoming(connection=CONNECTION+1)),1)
        self.assertEqual(struct.unpack('<III',m.state()[:12]),(CONNECTION+1,2,1))
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
        hardware_executed=False,stock_producers_and_decoders=True,
        sources={n:sha((ROOT/n).read_bytes()) for n in ('native/ram/bt_peer.c','native/ram/bt_peer.h','scripts/test_bt_peer.py')}),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
