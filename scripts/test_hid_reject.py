"""Execute the real stock incoming/disconnect/completion code under Unicorn.

UI APIs and the HID COM provider are mocked. No hardware behavior is proved.
"""
import json,struct,unittest
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import *
from build_hid_reject import ROOT,OUT,MAIN_BASE,CHANGES,build,candidate,original_sector,SECTOR_BASE,sha
P=lambda x:struct.pack('<I',x)
BOOK=0x100000;EVENT=0x101000;INFO=0x102000;OBJ=0x103000;VT=0x104000;STACK=0x10e000;END=0x10f000
GET=0x4538dd68;REJECT=0x105000;RELEASE=0x105004;GOTO=0x45227a38;DELETE=0x452281e4
GUI={0x455a7b4c,0x455a7b34,0x455a7b54,0x455d4340,0x455d24f4,0x455d4350,0x455d4330}
class Machine:
 def __init__(self,patched=True,provider=True):
  raw=bytearray((ROOT/'build/main.raw').read_bytes())
  if patched:
   for a,o,n in CHANGES:raw[a-MAIN_BASE:a-MAIN_BASE+len(n)]=n
  self.u=Uc(UC_ARCH_ARM,UC_MODE_THUMB);u=self.u;self.calls=[];self.provider=provider
  u.mem_map(MAIN_BASE,(len(raw)+4095)&~4095);u.mem_write(MAIN_BASE,bytes(raw))
  u.mem_map(BOOK,0x10000);u.mem_write(BOOK+56,P(INFO));u.mem_write(BOOK+40,b'\1')
  u.mem_write(EVENT+36,bytes(range(136)));u.mem_write(OBJ,P(VT))
  u.mem_write(VT+20,P(REJECT|1));u.mem_write(VT+12,P(RELEASE|1))
  u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,END|1)
  for i,reg in enumerate((UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7)):u.reg_write(reg,0xabc000+i)
  u.hook_add(UC_HOOK_CODE,self.hook)
 def hook(self,u,a,size,unused):
  if 0x455280ac<=a<0x455281a8 or 0x455293d8<=a<0x4552944c or 0x45529458<=a<0x4552946c:return
  r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
  self.calls.append((a,r));result=0
  if a==0x45527fc4:result=BOOK
  elif a==0x4538ddd8:u.mem_write(r[0],P(0)) # optional remote-name interface absent
  elif a==GET:u.mem_write(r[0],P(OBJ if self.provider else 0))
  elif a in (GOTO,DELETE,REJECT,RELEASE):pass
  elif a in GUI:result=0x106000
  else:raise AssertionError('Unexpected stock call '+hex(a))
  u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
 def run(self,a,r0=EVENT,r1=BOOK):
  self.u.reg_write(UC_ARM_REG_R0,r0);self.u.reg_write(UC_ARM_REG_R1,r1)
  self.u.emu_start(a|1,END,count=3000)
  assert self.u.reg_read(UC_ARM_REG_PC)==END
  assert self.u.reg_read(UC_ARM_REG_SP)==STACK
  assert [self.u.reg_read(r) for r in (UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7)]==[0xabc000+i for i in range(4)]
class Tests(unittest.TestCase):
 def test_exact_sector_and_no_unrelated_change(self):
  original=original_sector();new=candidate(SECTOR_BASE,original)
  changed={i for i,(a,b) in enumerate(zip(original,new)) if a!=b}
  expected={a-SECTOR_BASE+i for a,o,n in CHANGES for i,(x,y) in enumerate(zip(o,n)) if x!=y}
  self.assertEqual(changed,expected)
  with self.assertRaises(ValueError):candidate(SECTOR_BASE,bytes(len(original)))
  with self.assertRaises(ValueError):candidate(SECTOR_BASE+0x40000,original)
 def test_original_incoming_selects_accept_page(self):
  m=Machine(False);m.run(0x455280ac)
  self.assertEqual([r[:2] for a,r in m.calls if a==GOTO],[[BOOK,0x444d5818]])
 def test_patched_incoming_selects_only_disconnect_page(self):
  m=Machine();m.run(0x455280ac)
  self.assertEqual([r[:2] for a,r in m.calls if a==GOTO],[[BOOK,0x444d5984]])
  self.assertFalse(any(a in GUI for a,r in m.calls));self.assertEqual(m.u.reg_read(UC_ARM_REG_R0),1)
 def test_rejection_preserves_stock_request_and_release_without_GUI(self):
  stock=Machine(False);stock.run(0x455293d8)
  m=Machine();m.run(0x455293d8)
  self.assertTrue(any(a in GUI for a,r in stock.calls));self.assertFalse(any(a in GUI for a,r in m.calls))
  self.assertEqual([(a,r) for a,r in m.calls if a in (REJECT,RELEASE)],[(a,r) for a,r in stock.calls if a in (REJECT,RELEASE)])
  self.assertEqual([r for a,r in m.calls if a==REJECT],[[OBJ,0,0x7df,0]])
  self.assertFalse(any(a==DELETE for a,r in m.calls)) # async completion still owns book
 def test_missing_provider_follows_original_book_cleanup(self):
  m=Machine(provider=False);m.run(0x455293d8)
  self.assertEqual([r[0] for a,r in m.calls if a==DELETE],[BOOK]);self.assertFalse(any(a==REJECT or a in GUI for a,r in m.calls))
 def test_disconnect_completion_clears_pending_and_deletes_book(self):
  m=Machine();m.run(0x45529458)
  self.assertEqual(bytes(m.u.mem_read(BOOK+40,1)),b'\0');self.assertEqual([r[0] for a,r in m.calls if a==DELETE],[BOOK])
if __name__=='__main__':
 plan=build();suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
 result=unittest.TextTestRunner(verbosity=2).run(suite)
 proof=dict(passed=result.wasSuccessful(),tests=result.testsRun,patched_sha256=plan['patched_sha256'],hardware_verified=False,
  sources={name:sha((ROOT/name).read_bytes()) for name in ('scripts/build_hid_reject.py','scripts/test_hid_reject.py')},
  limitations='Stock ARM instructions executed; provider, UI and Bluetooth hardware mocked; no physical install.')
 (OUT/'verification.json').write_text(json.dumps(proof,indent=2)+'\n')
 raise SystemExit(not result.wasSuccessful())
