"""Execute the bridge launcher and all original HFP lifecycle cases offline.

The separately verified DSP block worker API is mocked here; its native AUC
callback/read/gate/cancellation cases are covered by test_dsp_read_capsule.py.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PC,UC_ARM_REG_LR
from test_bt_hf_capsule import Machine as HfMachine,Tests as HfTests,HEAP,STATE,MESSAGE,P
from build_bt_hf_dsp_block_bridge import build,OUT,HF
from build_ram_loader import symbols,sha
PCM=HEAP+0x8000
PCM_CODE=(PCM+16+996+31)&~31
class Machine(HfMachine):
    def __init__(self,*args,descriptor):
        self.descriptor=descriptor;self.pcm_env=0;self.pcm_calls=[];self.pcm_busy=False
        self.pcm_snapshot_fail=False;self.block_copy_n=128
        super().__init__(*args)
    def install_pcm(self):
        d=self.descriptor;self.pcm_env=PCM
        self.u.mem_write(PCM,struct.pack('<5I',0x43504231,d['CRC'],d['IMAGE_SIZE'],PCM_CODE,70001))
    def hook(self,u,a,size,data):
        r0=u.reg_read(UC_ARM_REG_R0);r1=u.reg_read(UC_ARM_REG_R1);result=0
        if a==0x44149d26 and bytes(u.mem_read(r1,15)).startswith(b'codex_dsp_b1\0'):
            assert r0==123;result=self.pcm_env
        elif a in [PCM_CODE+(self.descriptor[k]&~1) for k in ('PROBE','SNAPSHOT','CANCEL','COPY')]:
            assert r0==PCM+16
            kind=next(k for k in ('PROBE','SNAPSHOT','CANCEL','COPY') if a==PCM_CODE+(self.descriptor[k]&~1))
            self.pcm_calls.append(kind)
            if kind=='PROBE':
                assert 1<=r1<=4
                self.last_read_index=r1
                result=-1 if self.pcm_busy else 0
                if not result:self.pcm_busy=True
            elif kind=='COPY':
                assert 0<=r1<8
                result=self.block_copy_n
                if result>0:u.mem_write(u.reg_read(UC_ARM_REG_R2),bytes(128))
            elif kind=='SNAPSHOT':
                result=-1 if self.pcm_snapshot_fail else 0
                if not result:u.mem_write(r1,struct.pack('<26I',int(self.pcm_busy),0,0,12,1,0,int(self.pcm_busy),0,6,*([0]*17)))
        else:return super().hook(u,a,size,data)
        u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
class Tests(HfTests):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(HF/'worker.elf')
    def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names,descriptor=self.plan['pcm_descriptor'])
    def test_missing_or_unaligned_pcm_worker_rejected_without_allocation(self):
        self.launch();m=self.m;n=m.heap_allocs
        for ptr in (0,0xffffffff,PCM+1):
            m.pcm_env=ptr
            self.assertEqual(m.command(18),-1);self.assertEqual(m.command(19),-1)
        self.assertEqual(m.heap_allocs,n);self.assertFalse(m.pcm_calls)
    def test_wrong_pcm_identity_code_or_unstarted_owner_rejected(self):
        self.launch();m=self.m
        for offset in (0,4,8,12,16):
            m.install_pcm();m.u.mem_write(PCM+offset,P(0))
            self.assertEqual(m.command(18),-1);self.assertEqual(m.command(19),-1)
        self.assertFalse(m.pcm_calls)
    def test_pcm_start_snapshot_and_busy_rejection(self):
        self.launch();m=self.m;m.install_pcm();n=len(m.sent)
        self.assertEqual(m.command(19),0);self.assertFalse(m.pcm_busy)
        self.assertEqual(m.word(MESSAGE+68),116)
        self.assertEqual(m.word(MESSAGE+72+26*4),70001)
        self.assertEqual(m.word(MESSAGE+72+27*4),PCM_CODE)
        self.assertEqual(m.word(MESSAGE+72+28*4),self.plan['pcm_descriptor']['CRC'])
        self.assertEqual(m.command(18),0);self.assertTrue(m.pcm_busy)
        self.assertEqual(m.command(18),-1);self.assertEqual(len(m.sent),n)
    def test_snapshot_race_returns_error(self):
        self.launch();m=self.m;m.install_pcm();m.pcm_snapshot_fail=True
        self.assertEqual(m.command(19),-1)
    def test_stop_and_cancel_drain_pcm_and_hf(self):
        for event in (False,True):
            self.setUp();self.listen();m=self.m;m.install_pcm();m.command(18)
            if event:self.assertEqual(m.event(3),0)
            else:self.assertEqual(m.command(2),0)
            self.assertIn('CANCEL',m.pcm_calls);m.pump()
            self.assertEqual(m.state()[7],1)
    def test_all_fixed_read_indexes_map_without_allocations(self):
        self.launch();m=self.m;m.install_pcm();n=m.heap_allocs
        for index in range(1,5):
            m.pcm_busy=False
            self.assertEqual(m.command(18 if index==1 else 18+index),0)
            self.assertEqual(m.last_read_index,index)
        self.assertEqual(m.heap_allocs,n)
    def test_block_chunks_forward_only_bounded_indexes(self):
        self.launch();m=self.m;m.install_pcm()
        for command in range(32,40):
            self.assertEqual(m.command(command),0);self.assertEqual(m.word(MESSAGE+68),128)
        self.assertEqual(m.command(40),-1)
    def test_block_copy_invalid_lengths_rejected(self):
        self.launch();m=self.m;m.install_pcm()
        for n in (-1,0,31,33,132):
            m.block_copy_n=n;self.assertEqual(m.command(32),-1)
    def test_invalid_command_does_not_reach_pcm(self):
        self.launch();m=self.m;m.install_pcm()
        self.assertEqual(m.command(28),-1);self.assertFalse(m.pcm_calls)
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,
       'DSP_worker_API_mocked':True,'hardware_executed':False,'launcher_sha256':sha((OUT/'capsule.ram').read_bytes())},indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
