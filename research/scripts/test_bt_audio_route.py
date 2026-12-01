"""Execute stock route callback in ARM emulation, with all DSP/PCM IO mocked.

This identifies dispatch and reversible selector changes, NOT an HF audio path.
It never opens USB or calls anything on the handset.
"""
import hashlib,json,struct,unittest
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1]
BASE=0x44140000;FLAG=0x4c0495db;DATA=0x100000;STOP=0x110000;SP=0x10e000
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
RAW=(ROOT/'build/main.raw').read_bytes()
SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'

class RouteMachine:
    def __init__(self):
        assert hashlib.sha256(RAW).hexdigest()==SHA
        self.u=u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
        size=(len(RAW)+4095)&~4095
        u.mem_map(BASE,size);u.mem_write(BASE,RAW);u.mem_protect(BASE,size,UC_PROT_READ|UC_PROT_EXEC)
        u.mem_map(DATA,0x11000);u.mem_map(0x4c049000,4096)
        self.calls=[];self.busy=0
        u.hook_add(UC_HOOK_CODE,self.hook)
    def hook(self,u,addr,size,_):
        fixed={0x448fe03c:0,0x44ca3444:0,0x44ca347c:0,
            0x448fe048:6,0x448fe060:7,0x448fe06c:6,0x448fe078:7,
            0x448fd24c:0,0x448fd350:0,0x44c06918:0,
            0x448fd07c:0,0x448fd198:0,0x4490050c:self.busy,0x448fd4c0:0}
        if addr in fixed:
            args=tuple(u.reg_read(r) for r in REGS)
            self.calls.append((addr,args))
            u.reg_write(UC_ARM_REG_R0,fixed[addr]);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
        else:
            assert 0x448fc7a0<=addr<0x448fc8e2 or 0x448fc948<=addr<0x448fca88,hex(addr)
    def call(self,enabled):
        u=self.u;u.mem_write(DATA,bytes([1,enabled]))
        u.reg_write(UC_ARM_REG_R0,DATA);u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start(0x448fc949,STOP,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
        return u.reg_read(UC_ARM_REG_R0)
    def pcm(self):
        return [struct.pack('<II',r[1],r[2])[:5].hex() for a,r in self.calls if a==0x44c06918]
    def endpoints(self):
        return [(hex(a),r[0] if r[0]<0x80000000 else r[0]-0x100000000)
            for a,r in self.calls if a in (0x448fd07c,0x448fd198)]

class RouteTests(unittest.TestCase):
    def test_enable_changes_PCM_and_both_logical_endpoints(self):
        m=RouteMachine();m.call(1)
        self.assertEqual(bytes(m.u.mem_read(FLAG,1)),b'\1')
        self.assertEqual(m.pcm(),['0200000000'])
        self.assertEqual(m.endpoints(),[('0x448fd07c',-4),('0x448fd198',-4)])
    def test_disable_restores_different_stock_endpoints(self):
        m=RouteMachine();m.u.mem_write(FLAG,b'\1');m.call(0)
        self.assertEqual(bytes(m.u.mem_read(FLAG,1)),b'\0')
        self.assertEqual(m.pcm(),['0000000000'])
        self.assertEqual(m.endpoints(),[('0x448fd07c',-2),('0x448fd198',-3)])
    def test_busy_guard_does_not_change_route(self):
        m=RouteMachine();m.busy=1;m.call(1)
        self.assertEqual(bytes(m.u.mem_read(FLAG,1)),b'\0');self.assertFalse(m.pcm())
    def test_repeated_enable_does_not_reconfigure_PCM(self):
        m=RouteMachine();m.u.mem_write(FLAG,b'\1');m.call(1)
        self.assertFalse(m.pcm());self.assertFalse(m.endpoints())

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(RouteTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    report={'passed':result.wasSuccessful(),'tests':result.testsRun,'MAIN_sha256':SHA,
        'actual_firmware_executed':['0x448fc949','0x448fc7a1'],
        'mocked':['DSP operations','PCM request','logical channel allocation','audio availability checks'],
        'hardware_executed':False,'local_mic_earpiece_SCO_verified':False,
        'finding':'Stock callback globally replaces both logical channels with -4; local endpoints and DSP route are not established.'}
    (ROOT/'research/w300-bt-audio-route-emulation.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
