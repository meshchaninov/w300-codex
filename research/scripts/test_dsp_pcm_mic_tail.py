"""Independent expected routing/counts for the emitted C55x subset.

Does not claim real DSP instruction/cache/timing or acoustic verification.
"""
import json
import random
import unittest

from build_dsp_pcm_mic_tail import main, model, ROOT, OUT, DATA, STATE
from build_dsp_pcm_monitor import logical


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.report = main()

    def state(self, mode, status):
        mem = dict.fromkeys(DATA, 0)
        mem[STATE] = mode
        ports = {0x4003:status,0x4007:0,0x4008:0,0x401a:[],0x401b:[],0x4016:[],0x4017:[]}
        return mem, ports

    def test_both_directions_all_batch_sizes_ready_states_and_modes(self):
        rng = random.Random(300)
        for n in range(1,9):
            for status in (0,1,8,9,0xffff):
                for mode in range(5):
                    with self.subTest(n=n,status=status,mode=mode):
                        mic = [rng.randrange(65536) for _ in range(8)]
                        bt = [rng.randrange(65536) for _ in range(8)]
                        native = [rng.randrange(65536) for _ in range(8)]
                        mem, ports = self.state(mode,status)
                        mem.update({0x2b82:n,0x2b7e:n})
                        ports[0x401a]=bt.copy(); ports[0x401b]=mic.copy()
                        tx=model(self.code,ports,mem,start=0x162,buffers=dict(enumerate(native,0x5000)))
                        rx=model(self.code,ports,mem,start=0x2bd)
                        self.assertEqual(tx['return_pc'],0x1ec)
                        self.assertEqual(rx['return_pc'],0x351)
                        self.assertEqual(ports[0x4017],bt[:n] if mode==1 and status&1 else native[:n])
                        self.assertEqual(ports[0x4016],mic[:n] if mode==1 and status&8 else [])
                        self.assertEqual(ports[0x401a],bt[n:] if mode==1 and status&1 else bt)
                        self.assertEqual(ports[0x401b],mic[n:])
                        self.assertEqual(tx['pointers'],{0x2b84:0x5000+n,0x2b80:0x6000})
                        self.assertEqual(rx['pointers'],{0x2b84:0x5000,0x2b80:0x6000+n})
                        self.assertEqual(rx['buffers'],dict(enumerate(mic[:n],0x6000)))
                        self.assertFalse([w for w in tx['writes']+rx['writes'] if w[0] in (0x4007,0x4008)])

    def test_trace_after_batch_preserves_all_loop_instructions(self):
        baseline=logical((ROOT/'build/dsp-pcm-crossbridge-candidate/image.bin').read_bytes())
        for lo,hi in ((0x162,0x1bc),(0x1cc,0x2fe),(0x301,0x400)):
            self.assertEqual(self.code[lo:hi],baseline[lo:hi])
        self.assertEqual(self.code[0x1c4:0x1cc],bytes.fromhex('c9310000de060185'))
        for mode in range(5):
            for status in (0,1,8,9):
                for n in range(1,9):
                    mem,ports=self.state(mode,status)
                    mem.update({0x2b82:n,0x2b7e:n,0xde:0x5aa5})
                    ports[0x401b]=list(range(101,109));ports[0x401a]=list(range(201,209))
                    model(self.code,ports,mem,start=0x162,buffers=dict.fromkeys(range(0x5000,0x5008),0))
                    self.assertEqual(mem[0xde],0x5aa5)
                    model(self.code,ports,mem,start=0x2bd)
                    self.assertEqual(mem[0xde],100+n)

    def test_initialization_refusal_and_restoration(self):
        for mode in range(5):
            for p7,p8 in ((0,0),(1,0),(0,1),(0x3000,0x1010)):
                mem,ports=self.state(mode,9)
                ports[0x4007]=p7;ports[0x4008]=p8
                result=model(self.code,ports,mem)
                self.assertEqual(result['return_pc'],0x38a)
                self.assertFalse([r for r in result['reads'] if r[0] in (0x401a,0x401b)])
                if mode==0 and p7==p8==0:
                    self.assertEqual(result['writes'],[(0x4007,0x3000),(0x4008,0x1010)])
                    self.assertEqual((mem[STATE],mem[0xdf],mem[0xe0]),(1,0x3000,0x1010))
                elif mode==2:
                    self.assertEqual(result['writes'],[(0x4007,0),(0x4008,0)])
                    self.assertEqual((mem[STATE],mem[0xdf],mem[0xe0]),(3,0,0))
                else:
                    self.assertFalse(result['writes'])
                    self.assertEqual(mem[STATE],4 if mode==0 else mode)

    def test_complete_control_audio_restore_lifecycle(self):
        mem,ports=self.state(0,9)
        model(self.code,ports,mem)
        self.assertEqual(mem[STATE],1)
        mem.update({0x2b82:8,0x2b7e:8})
        for batch in range(32):
            mic=list(range(batch*8,batch*8+8));bt=[v^0xabcd for v in mic]
            ports[0x401a]=bt.copy();ports[0x401b]=mic.copy()
            ports[0x4016]=[];ports[0x4017]=[]
            model(self.code,ports,mem,start=0x162,buffers=dict.fromkeys(range(0x5000,0x5008),0))
            model(self.code,ports,mem,start=0x2bd)
            self.assertEqual(ports[0x4016],mic);self.assertEqual(ports[0x4017],bt)
        mem[STATE]=2
        model(self.code,ports,mem)
        self.assertEqual(mem[STATE],3)
        ports[0x401a]=[];ports[0x401b]=list(range(8));ports[0x4016]=[];ports[0x4017]=[]
        # Stale asserted ready bits must not cause any BT accesses after restore.
        model(self.code,ports,mem,start=0x162,buffers=dict.fromkeys(range(0x5000,0x5008),7))
        model(self.code,ports,mem,start=0x2bd)
        self.assertEqual(ports[0x4017],[7]*8);self.assertEqual(ports[0x4016],[])

    def test_original_pointer_sequences_and_accounting_are_preserved(self):
        original=logical((ROOT/'build/dsp-images/443e66cc.bin').read_bytes())
        labels=self.report['labels']
        for lo,hi in ((0x100,0x102),(0x105,0x162),(0x1ec,0x2bd),(0x351,0x400)):
            self.assertEqual(self.code[lo:hi],original[lo:hi])
        # Exact stock pointer/circular addressing operations, not replacements
        # inferred solely from the deliberately narrow linear-address model.
        self.assertIn(original[0x16d:0x17b],self.code[0x162:0x1a1])
        self.assertIn(original[0x2c8:0x2e0],self.code[0x2bd:0x301])
        for start,end_label,branch_target in ((0x162,'tx_last','tx_output'),(0x2bd,'rx_last','rx_last')):
            end=labels[end_label]
            repeats=[i for i in range(start,end) if self.code[i]==0x4a and self.code[i+1]&128]
            self.assertEqual(len(repeats),1)
            loop=repeats[0]+2
            self.assertEqual(loop+(self.code[repeats[0]+1]&127),end)
            self.assertLess(end+3-(repeats[0]&~3),61)
            branches=[i for i in range(loop,end) if self.code[i:i+2]==b'\x04\x74']
            self.assertEqual(len(branches),1)
            target=branches[0]+3+int.from_bytes(self.code[branches[0]+2:branches[0]+3],'big',signed=True)
            self.assertEqual(target,labels[branch_target])
            self.assertGreater(target,branches[0]);self.assertLessEqual(target,end)


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'subset-verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),
        tests=result.testsRun,route_cases=200,control_cases=20,lifecycle_batches=32,
        hardware_executed=False,full_DSP_emulation=False,candidate_sha256=Tests.report['candidate_sha256']),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
