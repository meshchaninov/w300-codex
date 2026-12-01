"""Mac uploader drives the compiled resident and actual relocated ARM demo."""
import json,struct,unittest
from unittest.mock import patch
from emulate_ram_loader import Machine,APP,OUT,plan
from ram_loader_host import RamPhone,allowed,validate_package,ROOT,sha

class Adapter:
 def __init__(self,m):self.m=m;self.commands=[]
 def query(self,c):
  assert allowed(c),c
  self.commands.append(c)
  identity={'AT':'OK','AT+CGMI':'Sony Ericsson','AT+CGMR':'R4EA031 prgCXC1123260_GENERIC_JE'}
  if c in identity:return identity[c]
  args=c.split('=',1)[1]
  if args.startswith('7,'):self.m.tick()
  return '\r\n'+self.m.at(args)+'\r\nOK\r\n'

class Tests(unittest.TestCase):
 def setUp(self):
  self.m=Machine();self.m.start();self.serial=Adapter(self.m);self.phone=RamPhone(self.serial)
  self.pause=patch('ram_loader_host.time.sleep',lambda _:None);self.pause.start();self.addCleanup(self.pause.stop)
 def test_two_versions_run_without_reboot(self):
  p=self.phone;p.identify();self.assertEqual(p.state()['sid'],1)
  for version in (1,2):
   p.upload(1,(OUT/f'hello-v{version}.ram').read_bytes());self.assertEqual(p.request(5,1),version)
   self.assertEqual(self.m.visible[-1],f'Hello from RAM v{version}')
  self.assertEqual(p.state()['sid'],1);self.m.close()
 def test_bad_local_package_sends_nothing(self):
  raw=bytearray((OUT/'hello-v1.ram').read_bytes());raw[-4:]=b'\xff'*4
  with self.assertRaises(ValueError):self.phone.upload(1,raw)
  self.assertEqual(self.serial.commands,[])
 def test_wire_corruption_rejected_previous_app_kept(self):
  p=self.phone;raw=(OUT/'hello-v1.ram').read_bytes();p.upload(1,raw)
  original=self.serial.query
  def corrupt(c):
   if c.startswith('AT*ECODEX=3,1,0,'):
    args=c.split(',');args[4]=str(int(args[4])^1);c=','.join(args)
   return original(c)
  self.serial.query=corrupt
  with self.assertRaisesRegex(RuntimeError,'CRC'):p.upload(1,(OUT/'hello-v2.ram').read_bytes())
  p.stop(1);p.request(5,1);self.assertEqual(self.m.visible[-1],'Hello from RAM v1')
 def test_unprivileged_mode_reported_no_execution(self):
  from unicorn.arm_const import UC_ARM_REG_CPSR
  self.m.u.reg_write(UC_ARM_REG_CPSR,(self.m.u.reg_read(UC_ARM_REG_CPSR)&~31)|16)
  with self.assertRaisesRegex(RuntimeError,'unprivileged'):self.phone.upload(1,(OUT/'hello-v1.ram').read_bytes())
  self.assertFalse(self.m.cache_calls);self.assertNotIn('Hello from RAM v1',self.m.visible)
 def test_old_protocol_stops_before_state(self):
  class Old:
   def __init__(self):self.commands=[]
   def query(self,c):
    self.commands.append(c)
    return {'AT':'OK','AT+CGMI':'Sony Ericsson','AT+CGMR':'R4EA031 prgCXC1123260_GENERIC_JE','AT*ECODEX=0':'+ECODEX:3,128,64'}[c]
  s=Old()
  with self.assertRaises(ValueError):RamPhone(s).identify()
  self.assertNotIn('AT*ECODEX=1',s.commands)
 def test_closed_screen_refuses_upload(self):
  self.m.close()
  with self.assertRaises(AssertionError):self.phone.upload(1,(OUT/'hello-v1.ram').read_bytes())
 def test_command_limits(self):
  for c in ('ATD123','AT+CFUN=1','AT*ECODEX=8','AT*ECODEX=2,0,32,0,0','AT*ECODEX=2,1,24577,0,0','AT*ECODEX=5,1,1','AT*ECODEX=7,1,65536'):
   self.assertFalse(allowed(c),c)
  self.assertTrue(allowed('AT*ECODEX=3,65535,24512,64,'+','.join(['65535']*32)))
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 (OUT/'host-tests.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'code_sha256':plan['code_sha256'],'host_sha256':sha((ROOT/'scripts/ram_loader_host.py').read_bytes())},indent=2)+'\n')
 if not result.wasSuccessful():raise SystemExit(1)
