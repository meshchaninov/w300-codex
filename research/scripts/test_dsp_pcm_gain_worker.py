"""New boot-lifetime identity; prove worker bytes match the fully tested p6.

Only the RAM package tag differs. Re-run launcher/identity/lifecycle checks;
the111/109-write fault matrix is not rerun against identical worker code.
"""
import json
import struct
import unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
import test_dsp_pcm_loopback_worker as baseline
from build_dsp_pcm_gain_worker import build,OUT
from build_ram_loader import ROOT,sha,symbols

class Machine(baseline.Machine):
 def hook(self,u,a,size,data):
  if a in (0x44149d26,0x44149d3a):
   r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)]
   assert r[0]==123 and bytes(u.mem_read(r[1],13))==b'codex_dsp_p9\0'
   result=self.env
   if a==0x44149d3a:self.env=r[2];result=1
   u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR));return
  return super().hook(u,a,size,data)

class Tests(baseline.Tests):
 @classmethod
 def setUpClass(cls):
  build();cls.blob=(OUT/'capsule.ram').read_bytes()
  cls.names=symbols(OUT/'launcher.elf');cls.wn=symbols(OUT/'worker.elf')
  old=ROOT/'build/dsp-pcm-loopback-v1'
  v=json.loads((old/'verification.json').read_text())
  assert v['passed'] and v['tests']==24 and v['launcher_sha256']==sha((old/'capsule.ram').read_bytes())
  left=(old/'worker.payload').read_bytes();right=(OUT/'worker.payload').read_bytes()
  assert struct.unpack_from('<I',left,24)[0]==174 and struct.unpack_from('<I',right,24)[0]==180
  assert left[:24]==right[:24] and left[28:]==right[28:], 'Worker code/relocations differ; full fault tests required'
  cls.identical_worker_sha256=sha(right[32:])
 def setUp(self):self.m=Machine(self.blob,dict(self.names),self.wn)

if __name__=='__main__':
 names=('test_full_config_and_program_restoration','test_reopen_reuses_worker_and_persistent_code',
        'test_fingerprint_mismatch_prevents_worker','test_cancel_restores_callback_before_reply_and_survives_erased_launcher')
 r=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(Tests(n) for n in names))
 (OUT/'verification.json').write_text(json.dumps({'passed':r.wasSuccessful(),'tests':r.testsRun,
  'hardware_executed':False,'identical_worker_to':'build/dsp-pcm-loopback-v1/worker.payload',
  'difference':'RAM header tag174 to180 only; worker code and relocations byte-identical',
  'baseline_fault_verification':'build/dsp-pcm-loopback-v1/verification.json',
  'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
 raise SystemExit(not r.wasSuccessful())
