"""Actual ARM local loader/relocator/AT parser. FS, AudioControl, provider
entry calls and OSE are modeled; existing provider suites cover their code.
This is NOT a handset audio verification."""
import json,re,struct,unittest
from unittest.mock import patch
import emulate_ram_loader as emu
from unicorn.arm_const import *
from build_local_client import build,OUT,ROOT,BASE,TABLE,sha,menu

class Machine(emu.Machine):
    def __init__(self,plan):
        self.plan=plan;super().__init__()
        self.files={item['path']:(OUT/'files'/name).read_bytes() for name,item in plan['files'].items()}
        self.modules=[];self.reads=[];self.stop_delay=0;self.stop_pending=False;self.provider_failure=False
        self.acquire_due=False;self.hold_acquire=False;self.hold_stop=False;self.prime_stops=0;self.prime_recordings=0
        self.api.update({0x4553cf74:'LOCAL_STAT',0x4553c700:'LOCAL_OPEN',0x4553d938:'LOCAL_CLOSE',
          0x4553db98:'LOCAL_READ',0x4553df40:'LOCAL_SEEK',0x453e0f3c:'RING_GAIN'})
        self.names=plan['symbols']
    def hook(self,u,address,size,_):
        name=self.api.get(address);r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        sp=u.reg_read(UC_ARM_REG_SP);result=0
        if address==self.plan['symbols']['module']:
            assert not self.in_at
            shared=self.word(r[0]+28);tag=self.word(shared+16)
            self.modules.append((tag,r[1]));provider=tag-226
            if r[1]==1 and 0<=provider<4:
                name=('hf','dsp','route','owner')[provider]
                manifest=json.loads((ROOT/'build/conversation-providers/manifest.json').read_text())['providers'][name]
                # The resident state offset is unchanged from v4. Find the
                # pointer used by module(): Shared.state starts at 49532.
                active=self.word(shared+128)
                # Derive state from disassembly-independent generated probe.
                state=shared+self.plan['state_offset']
                u.mem_write(state,struct.pack('<5I',1,0 if self.provider_failure else 1,0x4d000000,provider+1,manifest['image_bytes']))
            elif r[1]==1:
                assert not self.playing and not self.stop_pending
                assert self.volume==25 and self.controller==0
                assert self.prime_stops==1 and not self.session and not self.rec
                assert '/usb/other/codex-prime.amr' not in self.files
        elif address==0x4414a068:
            assert r[0] in (28,29) and r[1]==123 and emu.string(u,r[2])=='codex_ram_host_v4'
            if r[0]==29:self.env=r[3];result=1
            else:result=self.env
        elif name=='ALLOC':
            assert not self.in_at and r[1:3]==[1,5]
            result=emu.APP if r[0]<1024 else self.shared_address
        elif name in ('LOCAL_STAT','LOCAL_OPEN'):
            assert not self.in_at
            path=self.wide(r[0])+'/'+self.wide(r[1]);assert path.startswith('/usb/other/codex-')
            if name=='LOCAL_STAT':result=0 if path in self.files else -1
            else:
                assert r[2:]==[1,0x180] and self.word(sp)==0
                self.fd+=1;self.fds[self.fd]=[path,0];result=self.fd
        elif name in ('LOCAL_CLOSE','LOCAL_READ','LOCAL_SEEK'):
            assert not self.in_at
            path,pos=self.fds[r[0]]
            if name=='LOCAL_CLOSE':del self.fds[r[0]]
            elif name=='LOCAL_SEEK':
                result=r[1]+(len(self.files[path]) if r[2]==2 else 0);self.fds[r[0]][1]=result
            else:
                data=self.files[path][pos:pos+r[2]];self.reads.append(path)
                if data:u.mem_write(r[1],data)
                result=len(data);self.fds[r[0]][1]+=result
        elif name=='PLAY':
            assert r==[emu.AUDIO,0,0x30d6,0] and self.volume==30 and self.controller==1
            assert self.wide(self.word(sp))=='/usb/audio/codex-ringback.mp3' and self.word(sp+4)==0
            u.mem_write(self.word(sp+8),emu.P(42));self.playing=True
        elif name=='PLAY_STOP':
            assert r[:2]==[emu.AUDIO,42];self.stop_pending=True;self.calls.append('ring_stop')
        elif name=='RING_GAIN':
            assert r[0]==42
            if self.stop_pending:
                if self.stop_delay:self.stop_delay-=1
                else:self.playing=False;self.stop_pending=False
            result=0 if self.playing else -1
            if self.playing:u.mem_write(r[1],b'\xf7');u.mem_write(r[2],b'\3')
        elif name=='ACQUIRE':
            assert r[0]==emu.REC;self.session=True;self.acquire_due=True
        elif name=='RECORD':
            assert r[0]==emu.REC and self.session and r[3]==65536
            assert self.wide(r[2])+'/'+self.wide(r[1])=='/usb/other/codex-prime.amr'
            self.recording=True;self.prime_recordings+=1;self.files['/usb/other/codex-prime.amr']=b'#!AMR\n'
        elif name=='DELETE_FILE':
            assert self.wide(r[0])+'/'+self.wide(r[1])=='/usb/other/codex-prime.amr'
            self.files.pop('/usb/other/codex-prime.amr',None)
        else:return super().hook(u,address,size,_)
        u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def acquired(self):
        self.acquire_due=False
        self.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ac,16));self.call('raw_event',emu.SCRATCH,emu.APP)
    def stopped(self):
        self.pending=False;self.prime_stops+=1
        self.u.mem_write(emu.SCRATCH,struct.pack('<HH',0x37ab,3));self.call('raw_event',emu.SCRATCH,emu.APP)
    def tick(self):
        super().tick()
        if self.acquire_due and not self.hold_acquire:self.acquired()
        if self.pending and not self.hold_stop:self.stopped()

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();names=cls.plan['symbols']
        image=bytearray(emu.main);code=(OUT/'LocalClient.bin').read_bytes()
        image.extend(b'\xff'*max(0,BASE+len(code)-emu.MAIN_BASE-len(image)))
        image[BASE-emu.MAIN_BASE:BASE-emu.MAIN_BASE+len(code)]=code
        image[TABLE-emu.MAIN_BASE:TABLE-emu.MAIN_BASE+12]=bytes.fromhex(cls.plan['table_new'])
        cls.image=image
        # The offset is exported by the same C compiler, not hand-guessed.
        cls.plan['state_offset']=struct.unpack('<I',image[names['local_state_offset']-emu.MAIN_BASE:names['local_state_offset']-emu.MAIN_BASE+4])[0]
    def setUp(self):
        self.enterContext(patch.object(emu,'names',self.plan['symbols']))
        self.enterContext(patch.object(emu,'patched',self.image))
        self.m=Machine(self.plan);self.m.start()
    def ready(self):
        for _ in range(5):self.m.tick()
        self.assertEqual(self.m.word(self.m.shared_address+12),1)
        self.assertEqual(self.m.word(self.m.shared_address+16),231)
    def test_local_load_and_reopen_uses_no_transfer_or_file_reload(self):
        self.ready();m=self.m
        self.assertEqual(len(m.reads),5);self.assertEqual(m.modules,[(t,e) for t in range(226,230) for e in (1,3)])
        self.assertTrue(m.playing);self.assertEqual(m.at('0'),'+ERAM:4,64,24576,'+self.plan['bundle_id'])
        m.at('2,1,32,0,0',False)
        m.call('end_key',emu.APP,emu.GUI)
        for _ in range(21):
            if 'CLOSE_BOOK' in m.calls:break
            m.tick()
        self.assertIn('CLOSE_BOOK',m.calls);m.call('on_close',emu.APP)
        # Model FreeBook/new Book allocation before second open.
        m.u.mem_write(emu.APP,bytes(256));m.start();m.tick()
        self.assertEqual(len(m.reads),5);self.assertTrue(m.playing)
    def test_start_waits_for_ring_stop_and_volume_restore(self):
        self.ready();m=self.m;m.stop_delay=30
        response=m.at('5,1');seq=int(response.split(',')[1],16)
        for _ in range(30):m.tick()
        self.assertNotIn((231,1),m.modules)
        for _ in range(70):m.tick()
        self.assertIn((231,1),m.modules);self.assertEqual(m.calls.count('ring_stop'),1)
        self.assertIn('R,00000000,000000e7',m.at(f'7,1,{seq}'))
    def test_Back_during_acquire_waits_without_starting_recording(self):
        self.ready();m=self.m;m.hold_acquire=True;m.at('5,1')
        for _ in range(25):m.tick()
        self.assertTrue(m.acquire_due)
        m.call('end_key',emu.APP,emu.GUI);m.tick()
        self.assertNotIn('CLOSE_BOOK',m.calls);self.assertTrue(m.rec)
        m.acquired()
        self.assertEqual(m.prime_recordings,0)
        for _ in range(21):
            if 'CLOSE_BOOK' in m.calls:break
            m.tick()
        self.assertIn('CLOSE_BOOK',m.calls);self.assertFalse(m.rec)
        self.assertNotIn((231,1),m.modules)
    def test_Back_during_recording_waits_for_stop_ack_before_END(self):
        self.ready();m=self.m;m.hold_stop=True;m.at('5,1')
        for _ in range(25):m.tick()
        self.assertTrue(m.recording)
        m.call('end_key',emu.APP,emu.GUI)
        for _ in range(5):m.tick()
        self.assertTrue(m.pending);self.assertTrue(m.rec);self.assertNotIn('REC_END',m.calls)
        m.stopped()
        for _ in range(21):
            if 'CLOSE_BOOK' in m.calls:break
            m.tick()
        self.assertIn('CLOSE_BOOK',m.calls);self.assertFalse(m.rec)
        self.assertNotIn((231,1),m.modules)
    def test_missing_stop_ack_fails_closed_and_retains_native_recorder(self):
        self.ready();m=self.m;m.hold_stop=True;q=m.at('5,1');seq=int(q.split(',')[1],16)
        for _ in range(245):m.tick()
        self.assertTrue(m.pending);self.assertTrue(m.rec);self.assertNotIn('REC_END',m.calls)
        self.assertNotIn((231,1),m.modules)
        self.assertIn('R,00000006,',m.at(f'7,1,{seq}'))
    def test_stuck_tone_never_starts_conversation(self):
        self.ready();m=self.m;m.stop_delay=1000
        q=m.at('5,1');seq=int(q.split(',')[1],16)
        for _ in range(205):m.tick()
        self.assertNotIn((231,1),m.modules)
        self.assertIn('R,00000006,',m.at(f'7,1,{seq}'))
    def test_missing_corrupt_truncated_files_fail_before_provider_execution(self):
        for failure in ('missing','crc','length'):
            with self.subTest(failure=failure):
                m=Machine(self.plan);name='/usb/other/codex-hf.ram'
                if failure=='missing':del m.files[name]
                elif failure=='crc':m.files[name]=m.files[name][:-1]+bytes([m.files[name][-1]^1])
                else:m.files[name]=m.files[name][:-4]
                m.start();m.tick();self.assertFalse(m.modules);self.assertEqual(m.word(m.shared_address+28),6)
                self.assertFalse(m.fds)
    def test_provider_failure_does_not_advance_or_start_screen(self):
        m=self.m;m.provider_failure=True;m.tick()
        self.assertEqual(m.modules,[(226,1)]);self.assertEqual(len(m.reads),1)
        for _ in range(30):m.tick()
        self.assertFalse(m.playing);self.assertEqual(m.volume,25)
    def test_Back_during_load_never_starts_workers(self):
        m=self.m;m.call('end_key',emu.APP,emu.GUI)
        for _ in range(21):
            if 'CLOSE_BOOK' in m.calls:break
            m.tick()
        self.assertFalse(m.modules);self.assertFalse(m.reads);self.assertIn('CLOSE_BOOK',m.calls)
    def test_menu_preserves_other_main_menu_entries(self):
        source=(ROOT/'build/usb-voice/menu.usb-voice.ml').read_bytes()
        self.assertEqual(sha(source),'764700bf4f43936b2d97520aa8dcd268ccbc1c6b3b86e90ff00c265461924f46')
        result=menu(source);self.assertNotIn(b'USB conversation',result);self.assertNotIn(b'Auto record',result)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=result.wasSuccessful(),tests=result.testsRun,
      code_sha256=sha((OUT/'LocalClient.bin').read_bytes()),hardware_verified=False,
      mocked=['filesystem','AudioControl','provider entry calls','OSE'],actual_ARM_loader_and_MAIN_parser=True),indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
