"""Outgoing SCO ownership through stock request wrappers; no hardware IO."""
import json,struct,unittest
from test_bt_native import NativeMachine,ROOT,FLAGS,run,package,symbols,DATA,P,PEER,TAG
from build_ram_loader import sha
OUT=ROOT/'build/bt-sco-session-candidate'
STATE=DATA+256;EVENT=DATA+512
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUT.mkdir(exist_ok=True);objects=[]
        for name in ('bt_native','bt_sco_event','bt_sco_session'):
            obj=OUT/(name+'.o');objects.append(str(obj))
            run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(name+'.c')),'-o',str(obj))
        elf=OUT/'session.elf'
        run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_sco_begin','-o',str(elf),*objects)
        cls.blob,_=package(elf,126,0);cls.names=symbols(elf)
    def setUp(self):self.m=NativeMachine(self.blob,self.names)
    def begin(self):self.assertEqual(self.m.call('bt_sco_begin',STATE,TAG,DATA,1),1)
    def feed(self,id,handle=0x123,reason=0x13,tag=TAG,peer=PEER,status=0):
        if id in (0x3e8f,0x3e90,0x3e95):b=P(id)+P(tag)+bytes([status,0,0,0])
        else:b=(P(id)+P(tag)+peer+struct.pack('<H',handle)+bytes([reason])).ljust(32 if id==0x3e92 else 20,b'\0')
        self.m.u.mem_write(EVENT,b);return self.m.call('bt_sco_feed',STATE,EVENT,len(b))
    def phase(self):return self.m.word(STATE)
    def test_connect_requires_control_and_uses_new_link_selector(self):
        self.assertEqual(self.m.call('bt_sco_begin',STATE,TAG,DATA,0),-1);self.assertFalse(self.m.sent)
        self.begin();b=self.m.sent[-1]
        self.assertEqual(b[:16],P(0x3df1)+P(TAG)+b'\xff\xff'+PEER)
        self.assertEqual(self.phase(),1)
        self.assertEqual(self.m.call('bt_sco_begin',STATE,TAG,DATA,1),-1)
    def test_cancel_before_ack_closes_late_link(self):
        self.begin();self.m.call('bt_sco_stop',STATE);n=len(self.m.sent)
        self.assertEqual(self.feed(0x3e8f),0);self.assertEqual(len(self.m.sent),n)
        self.assertEqual(self.feed(0x3e92),0);self.assertEqual(self.phase(),3)
        self.assertEqual(self.m.sent[-1][:14],P(0x3df4)+P(TAG)+PEER)
        self.assertEqual(self.m.call('bt_sco_releasable',STATE),0)
        self.feed(0x3e95);self.assertEqual(self.m.call('bt_sco_releasable',STATE),0)
        self.feed(0x3e96);self.assertEqual(self.m.call('bt_sco_releasable',STATE),1)
    def test_accept_ack_and_cancel_before_late_connection(self):
        self.assertEqual(self.m.call('bt_sco_accept_owned',STATE,TAG,DATA,0x888),1)
        self.assertEqual(self.m.sent[-1][:9],P(0x3e1d)+P(TAG)+b'\1')
        self.assertEqual(self.m.delegated_owner,0x888)
        self.m.call('bt_sco_stop',STATE)
        self.assertEqual(self.feed(0x3e90),0);self.assertEqual(self.phase(),1)
        self.assertEqual(self.feed(0x3e92),0);self.assertEqual(self.phase(),3)
        self.assertEqual(self.m.sent[-1][:14],P(0x3df4)+P(TAG)+PEER)
        self.feed(0x3e95);self.assertEqual(self.phase(),3)
        self.feed(0x3e96);self.assertEqual(self.phase(),0)
    def test_accept_rejection_releases(self):
        self.assertEqual(self.m.call('bt_sco_accept_owned',STATE,TAG,DATA,0x888),1)
        self.assertEqual(self.feed(0x3e90,status=3),0);self.assertEqual(self.phase(),4)
    def test_async_failure_without_handle_releases(self):
        self.begin();self.feed(0x3e8f);self.feed(0x3e96,handle=0xffff,reason=0x1f)
        self.assertEqual(self.phase(),0);self.assertEqual(self.m.word(STATE+8),0x1f)
    def test_immediate_rejection_releases(self):
        self.begin();self.feed(0x3e8f,status=3)
        self.assertEqual(self.phase(),4);self.assertEqual(self.m.call('bt_sco_releasable',STATE),1)
    def test_foreign_peer_and_stale_tag_do_not_change_state(self):
        self.begin()
        self.assertEqual(self.feed(0x3e92,peer=b'abcdef'),-1)
        self.assertEqual(self.feed(0x3e92,tag=TAG+1),-1)
        self.assertEqual(self.phase(),1)
    def test_stop_is_idempotent_and_wrong_disconnect_handle_ignored(self):
        self.begin();self.feed(0x3e8f);self.feed(0x3e92)
        self.m.call('bt_sco_stop',STATE);n=len(self.m.sent)
        self.m.call('bt_sco_stop',STATE);self.assertEqual(len(self.m.sent),n)
        self.assertEqual(self.feed(0x3e96,handle=0x456),-1);self.assertEqual(self.phase(),3)
        self.feed(0x3e96);self.assertEqual(self.phase(),0)
if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'hardware_executed':False,'audio_route':False},indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
