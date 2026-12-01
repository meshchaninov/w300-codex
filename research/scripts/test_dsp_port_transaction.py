"""Compiled bounded transport; native DSP/OSE APIs mocked. No .ram upload."""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_native import NativeMachine,DATA,P,PID
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/dsp-port-transaction-candidate';STATE=DATA+0x100;PACKET=DATA+0x1000;SIGNAL=DATA+0x2000;REPLY=DATA+0x3000
def build():
 OUT.mkdir(exist_ok=True);obj=OUT/'transport.o';elf=OUT/'transport.elf'
 run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/dsp_port_transaction.c'),'-o',str(obj))
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','dsp_port_transaction','-o',str(elf),str(obj))
 blob,meta=package(elf,164,0)
 return blob,symbols(elf),meta
class Machine(NativeMachine):
 def __init__(self,*args):
  super().__init__(*args);self.u.mem_map(0x4c049000,4096)
  self.u.mem_write(0x4c0ba0bc,P(PID));self.u.mem_write(0x4c0496c4,P(PID))
  self.fail_alloc=False;self.fail_send=False;self.empty_waits=0;self.waits=[];self.packets=[];self.freed=[]
  self.bad_reply=None;self.signal_id=None;self.null_reply=False
 def hook(self,u,a,size,data):
  r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)];result=0
  if a==0x44ca3be8:result=PID
  elif a==0x449a07c0:
   assert r[0]==6;result=0 if self.fail_alloc else PACKET
  elif a==0x449a0e60:
   assert r==[12,PACKET,0];self.packets.append(bytes(u.mem_read(PACKET,6)));result=int(self.fail_send)
  elif a==0x44ca5df8:
   f=struct.unpack('<2I',u.mem_read(r[1],8));assert r[0]==500 and f in ((1,444),(1,445))
   self.waits.append((r[0],f))
   if len(self.waits)>self.empty_waits:
    op,slot,port=struct.unpack('<3H',self.packets[-1]);values=[op+1,slot,port]
    if self.bad_reply is not None:values[self.bad_reply]^=1
    u.mem_write(REPLY,struct.pack('<3H',*values));u.mem_write(SIGNAL,struct.pack('<2I',self.signal_id or f[1],0 if self.null_reply else REPLY));result=SIGNAL
  elif a==0x44ca5314:
   assert self.word(r[0])==SIGNAL;self.freed.append(SIGNAL);u.mem_write(r[0],P(0))
  elif a==0x449a081c:
   assert r[0] in (PACKET,REPLY);self.freed.append(r[0])
  else:return super().hook(u,a,size,data)
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def transact(self,kind=0,enable=0):return self.call('dsp_port_transaction',STATE,kind,enable)
 def state(self):return struct.unpack('<9I',self.u.mem_read(STATE,36))
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.blob,cls.names,cls.meta=build()
 def setUp(self):self.m=Machine(self.blob,self.names)
 def test_four_fixed_slot0_operations_exact_packets_and_cleanup(self):
  for kind in (0,1):
   for enable in (0,1):
    self.setUp();m=self.m;self.assertEqual(m.transact(kind,enable),0)
    self.assertEqual(m.packets,[struct.pack('<3H',0x902+2*kind,0,enable)])
    self.assertEqual(m.freed,[SIGNAL,REPLY]);self.assertEqual(m.state()[:5],(0,1,1,1,0))
 def test_native_owner_and_caller_guard(self):
  for a in (0x4c0ba0bc,0x4c0496c4):
   self.setUp();m=self.m;m.u.mem_write(a,P(PID+1));self.assertEqual(m.transact(),-1);self.assertFalse(m.packets)
 def test_no_arbitrary_kind_port_or_address(self):
  for k,e in ((2,0),(0,2),(0xffffffff,0),(0,0xffffffff)):
   self.assertEqual(self.m.transact(k,e),-1)
  self.assertFalse(self.m.packets)
 def test_delayed_reply_waits_same_request_without_resend(self):
  m=self.m;m.empty_waits=2;self.assertEqual(m.transact(),0)
  self.assertEqual(len(m.packets),1);self.assertEqual(len(m.waits),3);self.assertEqual(m.state()[0],0)
 def test_timeout_pins_uncertainty_and_refuses_further_commands(self):
  m=self.m;m.empty_waits=3;self.assertEqual(m.transact(),-4)
  self.assertEqual(m.state()[:5],(1,1,0,3,4));self.assertEqual(m.transact(1,1),-8)
  self.assertEqual(len(m.packets),1);self.assertFalse(m.freed)
 def test_invalid_reply_fields_and_signal_pin_uncertainty(self):
  for mode in (0,1,2,'signal','null'):
   self.setUp();m=self.m
   if mode=='signal':m.signal_id=999
   elif mode=='null':m.null_reply=True
   else:m.bad_reply=mode
   self.assertEqual(m.transact(),-5);self.assertEqual(m.transact(0,1),-8)
   self.assertEqual(m.freed,[SIGNAL] if mode=='null' else [SIGNAL,REPLY])
 def test_allocation_and_explicit_send_failure_ownership(self):
  m=self.m;m.fail_alloc=True;self.assertEqual(m.transact(),-2);self.assertFalse(m.packets);self.assertFalse(m.freed)
  self.setUp();m=self.m;m.fail_send=True;self.assertEqual(m.transact(),-3)
  self.assertEqual(m.freed,[PACKET]);self.assertFalse(m.waits);self.assertEqual(m.state()[0],0)
if __name__=='__main__':
 r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,'hardware_executed':False,
  'DSP_OSE_APIs_mocked':True,'upload_package_produced':False,'compiled_image_sha256':sha(Tests.blob)},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
