"""Exercise the ORIGINAL DTE firmware with our callbacks and OSE mocks.
No radio, USB or flash access. Native channel ownership, receive credits,
packetization and close are executed as ARM code, not reimplemented here.
"""
import json, struct, unittest
from test_bt_native import NativeMachine, ROOT, FLAGS, run, package, symbols, RAW, BASE, REGS, DATA, CODE, P
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0

OUT=ROOT/'build/bt-dte-candidate'
D=DATA+1024
CTX=D+52
SLOT=D
PRIMARY=0x4c023078
DYNAMIC=0x4c04e47c
EMPTY=0x443d9ce0
BT=0x10030
MANAGER=0x10020
OWN=0x10080
HANDLE=0x8001

def build():
    OUT.mkdir(exist_ok=True)
    obj=OUT/'dte.o';elf=OUT/'dte.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/bt_dte.c'),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_dte_init','-o',str(elf),str(obj))
    blob,meta=package(elf,117,684)
    (OUT/'abi.json').write_text(json.dumps(meta,indent=2)+'\n')
    return blob,symbols(elf)

class Machine(NativeMachine):
    def __init__(self,b,n):
        super().__init__(b,n)
        self.u.mem_map(0x4c020000,0x30000)
        self.u.mem_write(0x4c03a0f8,P(MANAGER))
        self.u.mem_write(PRIMARY,P(EMPTY))
        self.sources={};self.log=[];self.sent=[];self.freed=[]
    def allocate(self,n,signal,source=OWN):
        p=self.next;self.next+=(n+31)&~31
        assert self.next<0x10c000
        self.allocations[p]=n;self.sources[p]=source
        self.u.mem_write(p,P(signal)+b'\xa5'*(n-4));return p
    def hook(self,u,address,size,_):
        self.trace.append(address)
        r=[u.reg_read(x) for x in REGS]
        ret=None
        if address==0x44c9db54:ret=self.allocate(r[0],r[1])
        elif address==0x44c9db5c:
            ptr=self.word(r[0]);n=self.allocations.pop(ptr)
            self.sent.append((r[1],bytes(u.mem_read(ptr,n))))
            u.mem_write(r[0],P(0));ret=0
        elif address==0x44ca6270:ret=self.sources[self.word(r[0])]
        elif address==0x44ca5314:
            ptr=self.word(r[0]);assert ptr in self.allocations
            self.freed.append(ptr);del self.allocations[ptr];u.mem_write(r[0],P(0));ret=0
        elif address==0x44ca5df8:
            assert r[0]==0,'unexpected blocking receive'
            ret=0
        elif address==0x44ca3be8:ret=OWN
        elif address==0x44bfe668:
            self.log.append(r);ret=0
        elif BASE<=address<BASE+len(RAW):
            assert 0x449a1000<=address<0x449a2970,hex(address)
        if ret is not None:
            u.reg_write(UC_ARM_REG_R0,ret);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def initialize(self):
        self.call('bt_dte_init',D)
        assert self.call('bt_dte_claim',D,OWN)==0
        self.u.mem_write(D+132,P(1)) # accepting
    def feed(self,content,source=BT):
        p=self.allocate(len(content),struct.unpack_from('<I',content)[0],source)
        self.u.mem_write(p,content);self.u.mem_write(DATA+64,P(p))
        result=self.call('bt_dte_feed',D,DATA+64,len(content),source,bt_pid=BT,manager_pid=MANAGER)
        return result,p
    def call(self,name,*args,**extra):
        # ARM ABI args5/6 go above SP, native functions preserve them normally.
        if extra:
            from test_bt_native import STACK
            self.u.mem_write(STACK,struct.pack('<II',extra['bt_pid'],extra['manager_pid']))
        return super().call(name,*args)
    def control(self,subtype,handle=HANDLE):
        b=bytearray(32);struct.pack_into('<I',b,0,0x41b);b[4]=subtype
        struct.pack_into('<I',b,8,handle);return b
    def open(self):
        b=self.control(0);struct.pack_into('<H',b,16,128);b[18]=1
        return self.feed(bytes(b))
    def data(self,b):return self.feed(P(HANDLE)+struct.pack('<H',len(b))+b)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def setUp(self):self.m=Machine(self.blob,self.names)
    def test_init_and_claim_guard(self):
        m=self.m;m.initialize()
        self.assertEqual(m.word(PRIMARY),DYNAMIC);self.assertEqual(m.word(DYNAMIC),OWN)
        self.assertEqual(m.sent[0][0],MANAGER);self.assertEqual(m.sent[0][1][:5],P(0x421)+b'\0')
        self.assertEqual(m.call('bt_dte_claim',D,OWN),-1)
        self.assertEqual(m.call('bt_dte_release',D),-1)
        m.u.mem_write(D+132,P(0));self.assertEqual(m.call('bt_dte_release',D),0)
        self.assertEqual(m.word(PRIMARY),EMPTY);self.assertEqual(m.word(DYNAMIC),0)
    def test_does_not_replace_existing_protocol(self):
        m=self.m;m.call('bt_dte_init',D);m.u.mem_write(DYNAMIC,P(123))
        self.assertEqual(m.call('bt_dte_claim',D,OWN),-1)
        self.assertEqual(m.word(DYNAMIC),123);self.assertEqual(m.word(PRIMARY),EMPTY)
    def test_open_ack_and_slot(self):
        m=self.m;m.initialize();result,p=m.open()
        self.assertEqual(result,1);self.assertIn(p,m.freed)
        self.assertEqual(m.sent[-1][0],BT)
        ack=m.sent[-1][1];self.assertEqual(ack[:7],P(0x41d)+struct.pack('<HB',256,1))
        self.assertEqual(m.word(SLOT+24),HANDLE);self.assertEqual(m.word(SLOT+28),BT)
        self.assertEqual(m.word(SLOT),D);self.assertEqual(m.word(D+140),1)
    def test_receive_consumes_and_returns_credit(self):
        m=self.m;m.initialize();m.open();payload=b'AT+BRSF=0\r'
        result,p=m.data(payload)
        self.assertEqual(result,1);self.assertIn(p,m.freed)
        self.assertEqual(m.word(SLOT+4),0);self.assertEqual(m.word(DATA+64),0)
        self.assertEqual(m.word(D+148),len(payload))
        self.assertEqual(bytes(m.u.mem_read(D+172,len(payload))),payload)
        dest,ack=m.sent[-1];self.assertEqual(dest,BT)
        self.assertEqual(ack[:5],P(0x41b)+b'\3')
        self.assertEqual(struct.unpack_from('<I',ack,8)[0],HANDLE)
        self.assertEqual(struct.unpack_from('<H',ack,12)[0],len(payload))
    def test_write_packet_and_credit(self):
        m=self.m;m.initialize();m.open();b=b'AT+CIND=?\r';m.u.mem_write(DATA,b)
        self.assertEqual(m.call('bt_dte_write',D,DATA,len(b)),0)
        dest,msg=m.sent[-1];self.assertEqual(dest,BT)
        self.assertEqual(msg[:6+len(b)],P(HANDLE)+struct.pack('<H',len(b))+b)
        self.assertEqual(struct.unpack('<H',m.u.mem_read(D+22,2))[0],512-len(b))
        ack=m.control(3);struct.pack_into('<H',ack,12,len(b));m.feed(bytes(ack))
        self.assertEqual(struct.unpack('<H',m.u.mem_read(D+22,2))[0],512)
    def test_echo_and_close_no_leaks(self):
        m=self.m;m.initialize();m.open();m.u.mem_write(D+136,P(1));m.data(b'echo\r')
        self.assertEqual(m.word(D+152),5)
        result,p=m.feed(bytes(m.control(1)))
        self.assertEqual(result,1);self.assertIn(p,m.freed)
        self.assertEqual(m.word(D+144),1);self.assertEqual(m.word(D+24),0)
        self.assertEqual(m.sent[-1],(BT,P(0x41e)))
        self.assertFalse(m.allocations)
    def test_spoof_truncation_and_oversize_rejected(self):
        m=self.m;m.initialize();m.open()
        before=len(m.sent)
        for data,source in [(bytes(m.control(1)),999),(P(HANDLE)+b'\xff\xff',BT),
                            (P(0x41b)+bytes(4),BT),(P(0x41c)+bytes([6,0,0,0]),MANAGER)]:
            result,p=m.feed(data,source);self.assertEqual(result,-1)
            self.assertNotIn(p,m.freed) # caller still owns rejected signal
        self.assertEqual(len(m.sent),before);self.assertEqual(m.word(D+24),HANDLE)

if __name__=='__main__':unittest.main()
