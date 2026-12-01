"""Execute launcher, independently relocated worker and original BT wrappers.

OSE scheduling, allocation, cache maintenance and GUI are mocked. The key
check destroys the module bank while native responses are pending: the
copied worker must still cancel and free its service without that bank.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_PC,UC_ARM_REG_LR
from build_bt_hf_capsule import build,OUT
from build_ram_loader import symbols,sha,ROOT
from test_bt_owner import WorkerMachine,MMI,WORKER,PID
from test_bt_native import NativeMachine,CODE,DATA,P
API=DATA+128;STATE=DATA+256;MESSAGE=DATA+2048;HEAP=0x400000
class Machine(WorkerMachine):
    def __init__(self,blob,names,worker_names):
        super().__init__(blob,names);self.worker_names=worker_names
        self.u.mem_map(HEAP,0x10000);self.u.mem_map(0x120000,4096);self.u.mem_map(0x4c05c000,4096)
        self.u.mem_map(0x4c020000,0x30000);self.u.mem_write(0x4c03a0f8,P(0x999));self.u.mem_write(0x4c023078,P(0x443d9ce0))
        self.env=0;self.heap_allocs=0;self.heap_frees=[];self.cache=[]
        self.fail_alloc=False;self.fail_publish=False;self.ambiguous_publish=False;self.visible=[]
        self.u.mem_write(0x4c0ba014,P(0xaaa));self.u.mem_map(0x4c0ab000,4096)
        self.u.mem_write(0x4c0ba0bc,P(0xbbb))
        self.u.mem_write(API,struct.pack('<5I',3,0,0x120001,0x120005,1))
    def hook(self,u,address,size,data):
        r=[u.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        result=0
        if 0x44c101e0<=address<0x44c1025e or 0x449a1000<=address<0x449a2970 or 0x44c07cd0<=address<0x44c07e40 or 0x44c02440<=address<0x44c0265c:return
        if address==0x4418fdf0 and getattr(self,'stock_context',False):result=65779
        elif address==0x4418fcdc and getattr(self,'stock_context',False):
            result=0 if getattr(self,'fail_intent_alloc',False) else self.allocate(r[0],r[1],65779)
        elif address==0x44967384:
            u.mem_write(r[1],getattr(self,'getter_peer',b'abcdef'))
        elif address==0x45136190:
            self.forwarded=getattr(self,'forwarded',[])+[r[:2]];result=123
        elif address==0x44c9db54:
            result=0 if r[0]==40 and getattr(self,'fail_accept_alloc',False) else self.allocate(r[0],r[1],WORKER)
        elif address==0x44c991a0:
            assert r[1:3]==[WORKER,PID]
            ptr=self.word(r[0]);n=self.allocations.pop(ptr)
            self.sources.pop(ptr);self.sent.append(bytes(u.mem_read(ptr,n)));u.mem_write(r[0],P(0))
            self.delegated_owner=r[1]
        elif address==0x44c9db5c:
            ptr=self.word(r[0]);n=self.allocations.pop(ptr)
            assert r[1] in (PID,0x999,0xaaa,0xbbb)
            self.sent.append(bytes(u.mem_read(ptr,n)));u.mem_write(r[0],P(0))
        elif address in (0x44ca6270,0x44ca5314):
            return WorkerMachine.hook(self,u,0x4418fd38 if address==0x44ca6270 else 0x4418fd08,size,data)
        elif address==0x44ca5df8:assert r[0]==0
        elif address==0x44bfe668:pass
        elif address==0x44ca3be8:result=WORKER
        elif address==0x453dc168:
            self.heap_allocs+=1;self.alloc_size=r[0]
            assert r[1:3]==[1,5] and r[0]<16384
            result=0 if self.fail_alloc else HEAP
        elif address==0x453dce9c:self.heap_frees.append(r[0])
        elif address==0x4418fe28:assert r[0]==MMI;result=123
        elif address in (0x44149d26,0x44149d3a):
            assert r[0]==123
            key=bytes(u.mem_read(r[1],19));assert key.startswith(b'codex_bt_hf_15\0')
            if address==0x44149d26:result=0 if self.ambiguous_publish else self.env
            elif not self.fail_publish:self.env=r[2];result=1
        elif address in (0x441419ec,0x441419e0,0x44141a1c):
            self.cache.append((address,r[:2]))
        elif address==0x120000:
            raw=bytes(u.mem_read(r[1],128));end=next(i for i in range(0,128,2) if raw[i:i+2]==b'\0\0')
            label=raw[:end].decode('utf-16le')
            self.visible.append(label)
        elif address==0x120004:assert r[1]==200
        else:
            if address==0x4418fdd4:
                self.code=self.word(HEAP+12)
                self.names['bt_owner_entry']=self.code+self.worker_names['bt_hf_owner_entry']-CODE
            return super().hook(u,address,size,data)
        u.reg_write(UC_ARM_REG_R0,result);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def call(self,name,*args):
        from test_bt_native import REGS,STACK,STOP
        from unicorn.arm_const import UC_ARM_REG_SP
        u=self.u
        for reg,val in zip(REGS,(*args,0,0,0,0)[:4]):u.reg_write(reg,val)
        u.reg_write(UC_ARM_REG_SP,STACK);u.reg_write(UC_ARM_REG_LR,STOP|1)
        u.emu_start((CODE+self.names[name])|1,STOP,count=150000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==STACK
        r=u.reg_read(UC_ARM_REG_R0);return r if r<0x80000000 else r-0x100000000
    def event(self,event,data=0):return self.call('module_entry',API,STATE,event,data)
    def command(self,command):
        self.u.mem_write(MESSAGE,P(1)+bytes([command])+bytes(199))
        return self.event(4,MESSAGE)
    def state(self):return struct.unpack('<29I',self.u.mem_read(HEAP+16+776,116))


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=build();cls.blob=(OUT/'capsule.ram').read_bytes()
        cls.names=symbols(OUT/'launcher.elf');cls.worker_names=symbols(OUT/'worker.elf')
    def setUp(self):self.m=Machine(self.blob,dict(self.names),self.worker_names)
    def launch(self):
        self.assertEqual(self.m.event(1),0)
        self.assertEqual(self.m.create_count,0);self.assertEqual(self.m.command(0),0)
        self.assertEqual(self.m.command(13),0);self.m.pump()
        self.assertEqual(self.m.state()[4],2);self.assertEqual(self.m.state()[6],0)
    def native(self,b,source=PID):
        m=self.m;ptr=m.allocate(len(b),struct.unpack_from('<I',b)[0],source)
        m.u.mem_write(ptr,b);m.queue.append(ptr);m.pump()
    def listen(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);m.reply(tag=0x4340002c)
        for i in range(3):self.native(struct.pack('<III',0x3ec4,0x43400028+i,0))
        for i in range(8):
            self.assertEqual(m.state()[0],2)
            self.native(struct.pack('<III',0x3ec3 if i in (4,5) else 0x3ec5,0x43400020+i,0))
        self.assertEqual(m.state()[0],3);self.assertEqual(m.state()[19],8)
    def connection(self,sub):
        b=bytearray(32);struct.pack_into('<I',b,0,0x41b);b[4]=sub
        struct.pack_into('<I',b,8,0x8001);struct.pack_into('<H',b,16,256);b[18]=1
        self.native(bytes(b))
    def reply(self,text):
        b=text.encode();self.native(P(0x8001)+struct.pack('<H',len(b))+b)
    def last_command(self):
        frames=[b for b in self.m.sent if b[:4]==P(0x8001)]
        b=frames[-1];n=struct.unpack_from('<H',b,4)[0]
        if len(frames)>getattr(self,'credited',0):
            ack=bytearray(32);struct.pack_into('<I',ack,0,0x41b);ack[4]=3
            struct.pack_into('<I',ack,8,0x8001);struct.pack_into('<H',ack,12,n)
            self.credited=len(frames);self.native(bytes(ack))
        return b[6:6+n]
    def stop(self):
        m=self.m;m.command(2);m.pump()
        if m.state()[24]:
            self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
            self.native((P(0x3e94)+P(0x4340002c)+P(m.state()[24])).ljust(16,b'\0'))
        if m.state()[9]:self.connection(1)
        m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertFalse(m.allocations)
    def test_publish_and_remove_owned_record(self):
        self.listen();self.stop()
    def test_cancel_closes_rfcomm_and_drains_all_owners_before_removing_service(self):
        self.listen();m=self.m;self.connection(0)
        self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+b'abcdef'+bytes([7,33])+bytes(8))
        start=len(m.sent);m.command(2);m.pump()
        self.assertIn(struct.pack('<III',0x3df3,0x4b400020,0x220001),m.sent[start:])
        self.assertNotIn(P(0x3e1b),[x[:4] for x in m.sent[start:]])
        self.native(P(0x3e93)+P(0x4b400020)+bytes(4),source=0x999)
        self.assertEqual(m.state()[0],3)
        self.native(P(0x3e93)+P(0x4b400021)+bytes(4))
        self.assertEqual(m.state()[0],3)
        self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
        self.assertEqual(m.state()[0],3)
        self.native((P(0x3e94)+P(0x4340002c)+P(0x220001)).ljust(16,b'\0'))
        self.assertEqual(m.state()[0],3) # DTE still owns its callback/data slot.
        self.connection(1);self.assertEqual(m.state()[0],4)
        m.reply(0x3ec9,tag=0x4340002c)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertFalse(m.allocations)
    def test_failed_rfcomm_close_retains_service_and_does_not_repeat_request(self):
        self.listen();m=self.m;self.connection(0)
        self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+b'abcdef'+bytes([7,33])+bytes(8))
        m.command(2);m.pump();self.native(P(0x3e93)+P(0x4b400020)+P(3))
        n=len(m.sent);m.command(4);m.pump();m.command(4);m.pump()
        self.assertEqual(len(m.sent),n);self.assertEqual(m.state()[0],3)
        self.assertEqual(m.state()[6],1)
        m.command(12);self.assertEqual(m.word(MESSAGE+72+21*4),3)
        self.assertEqual(m.word(MESSAGE+72+22*4),3)
    def test_local_close_finishes_without_remote_indication_in_either_ack_dte_order(self):
        for ack_first in (True,False):
            self.setUp();self.listen();m=self.m;self.connection(0)
            self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+b'abcdef'+bytes([7,33])+bytes(8))
            m.command(2);m.pump()
            self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
            if ack_first:self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
            else:self.connection(1)
            self.assertEqual(m.state()[0],3);self.assertEqual(m.state()[24],0x220001)
            if ack_first:self.connection(1)
            else:self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
            self.assertEqual(m.state()[0],4);self.assertEqual(m.state()[24],0)
            m.reply(0x3ec9,tag=0x4340002c)
            self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[28],1)
            self.assertFalse(m.allocations)
    def test_explicit_held_service_recovery_requires_closed_transports_and_is_single_use(self):
        self.listen();m=self.m
        m.command(2);m.pump();m.reply(0x3ec9,status=3,tag=0x4340002c)
        self.connection(0)
        self.assertEqual(m.state()[0],5);self.assertEqual(m.command(11),-1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);self.connection(1)
        self.assertEqual(m.state()[6],1);self.assertEqual(m.event(1),0)
        self.assertEqual(m.command(11),0);m.pump()
        self.assertEqual(m.state()[0],4);self.assertEqual(m.sent[-1][:4],P(0x3e1b))
        m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertEqual(m.command(11),-1);self.assertFalse(m.allocations)
    def guard_fixture(self):
        m=self.m;g=HEAP+16+1568;root=0x4c05c500;common=0x4c05c600;ctx=0x4c05c400
        m.u.mem_write(0x4c05c278,P(ctx));m.u.mem_write(ctx+12,P(root))
        m.u.mem_write(root,P(0x444a8780)+P(common));m.u.mem_write(root+24,P(0x444a87ec)+P(common));m.u.mem_write(common,P(root))
        for name in ('bt_sco_guard_install','bt_sco_guard_restore'):
            m.names[name]=m.code+self.worker_names[name]-CODE
        m.u.mem_write(DATA,b'abcdef')
        return g,root+24
    def test_policy_observer_survives_erased_module_and_restores_exact_pointer(self):
        self.launch();m=self.m;g,target=self.guard_fixture()
        self.assertEqual(m.call('bt_sco_guard_install',g,DATA),0)
        self.assertEqual(m.word(target),g+36)
        m.names['policy_trampoline']=g+104-CODE
        device=DATA+5000;m.u.mem_write(device,P(0x443d5e08))
        m.u.mem_write(CODE,bytes(65536))
        self.assertEqual(m.call('policy_trampoline',target,device),123)
        self.assertEqual(m.forwarded,[[target,device]])
        self.assertEqual((m.word(g+16),m.word(g+20)),(1,1))
        m.u.mem_write(g+28,b'xxxxxx')
        self.assertEqual(m.call('policy_trampoline',target,device),123)
        self.assertEqual((m.word(g+16),m.word(g+20)),(2,1))
        self.assertEqual(m.call('bt_sco_guard_restore',g),0)
        self.assertEqual(m.word(target),0x444a87ec);self.assertEqual(m.word(g+8),0)
    def test_policy_observer_refuses_foreign_vtable_and_preserves_conflicting_update(self):
        self.launch();m=self.m;g,target=self.guard_fixture()
        m.u.mem_write(target,P(0x444a8830))
        self.assertEqual(m.call('bt_sco_guard_install',g,DATA),-1)
        self.assertEqual(m.word(target),0x444a8830)
        m.u.mem_write(target,P(0x444a87ec));self.assertEqual(m.call('bt_sco_guard_install',g,DATA),0)
        m.u.mem_write(target,P(0x444a8830))
        self.assertEqual(m.call('bt_sco_guard_restore',g),-1)
        self.assertEqual(m.word(target),0x444a8830);self.assertEqual(m.word(g+8),1)
    def gate_fixture(self):
        self.listen();m=self.m;g,target=self.guard_fixture();peer=b'abcdef'
        self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+peer+bytes([7,33])+bytes(8))
        self.connection(0);self.last_command()
        self.reply('+BRSF: 0\r\nOK\r\n');self.last_command()
        self.reply('+CIND: ("call",(0,1)),("callsetup",(0-3)),("callheld",(0-2))\r\nOK\r\n');self.last_command()
        self.reply('+CIND: 0,0,0\r\nOK\r\n');self.last_command();self.reply('OK\r\n')
        self.assertEqual(m.state()[16],5);self.assertEqual(m.word(target),g+36)
        table=0x4c05c700;pending=0x4c05c800
        m.u.mem_write(0x4c0ab360,P(table));m.u.mem_write(table,P(65779)+P(109)+P(WORKER)+P(0x434b0002)+P(0))
        m.u.mem_write(0x4c04b580,P(pending));m.u.mem_write(pending+12,peer[::-1])
        m.u.mem_write(0x4c04b408+20,peer+struct.pack('<HH',0x123,0xffff));m.u.mem_write(0x4c04b408+38,b'\1')
        m.names['policy_trampoline']=g+104-CODE
        device=DATA+5000;m.u.mem_write(device,P(0x443d5e08))
        m.command(8);m.stock_context=True
        return g,target,device
    def open_audio_fixture(self):
        g,target,device=self.gate_fixture();m=self.m
        m.call('policy_trampoline',target,device);m.stock_context=False;m.pump()
        self.native(P(0x3e90)+P(0x60000001)+bytes(4))
        self.native((P(0x3e92)+P(0x60000001)+b'abcdef'+struct.pack('<H',0x234)).ljust(32,b'\0'))
        self.assertEqual(m.state()[21],2)
        self.assertEqual(m.command(14),0);m.pump()
        self.assertEqual(m.sent[-1][:8],P(0x3c58)+P(0x70000001))
        self.assertEqual(m.sent[-1][9:15],bytes([0,253,254,0,0,208]))
        return HEAP+16+1744
    def audio_reply(self,id=0x3c8f,status=0,tag=0x70000001,source=0xbbb):
        b=bytearray(24);struct.pack_into('<II',b,0,id,tag);b[8]=status
        b[15:21]=b'\x21\0\1\xff\2\xff';self.native(bytes(b),source)
    def test_audio_is_explicit_and_requires_open_sco(self):
        self.listen();m=self.m;n=len(m.sent);m.command(14);m.pump()
        self.assertEqual(len(m.sent),n);self.assertEqual(m.word(HEAP+16+1744),0)
        self.stop()
    def test_audio_close_owns_descriptor_and_does_not_repeat_open(self):
        a=self.open_audio_fixture();m=self.m;self.audio_reply();self.assertEqual(m.word(a),2)
        n=len(m.sent);m.command(14);m.pump();self.assertEqual(len(m.sent),n)
        m.command(15);m.pump();self.assertEqual(m.word(a),3)
        self.assertEqual(m.sent[-1][9:15],b'\x21\0\1\xff\2\xff')
        self.audio_reply(0x3c90);self.assertEqual(m.word(a),0)
        m.command(14);m.pump();self.assertEqual(m.sent[-1][:8],P(0x3c58)+P(0x70000002))
        self.audio_reply(tag=0x70000001);self.assertEqual(m.word(a),1)
    def test_audio_filters_wrong_sender_and_stale_tag(self):
        a=self.open_audio_fixture();self.audio_reply(source=PID);self.assertEqual(self.m.word(a),1)
        self.audio_reply(tag=0x70000002);self.assertEqual(self.m.word(a),1)
        self.audio_reply();self.assertEqual(self.m.word(a),2)
    def test_audio_cancel_late_open_survives_erased_launcher_and_delays_rfcomm_close(self):
        a=self.open_audio_fixture();m=self.m;m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.native((P(0x3e96)+P(0x60000001)+b'abcdef'+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
        self.assertNotIn(P(0x3df3),[x[:4] for x in m.sent])
        self.audio_reply();self.assertEqual(m.word(a),3)
        self.audio_reply(0x3c90);self.assertEqual(m.word(a),0)
        self.assertEqual(m.sent[-1][:4],P(0x3df3))
    def test_audio_close_error_pins_owner_without_retry(self):
        a=self.open_audio_fixture();m=self.m;self.audio_reply();m.command(15);m.pump()
        self.audio_reply(0x3c90,status=6);self.assertEqual(m.word(a),4)
        n=len(m.sent);m.command(15);m.pump();self.assertEqual(len(m.sent),n)
        self.assertEqual(m.state()[6],1)

    def test_gate_accepts_only_once_and_drains_late_link_after_gui_erased(self):
        g,target,device=self.gate_fixture();m=self.m
        self.assertEqual(m.call('policy_trampoline',target,device),0)
        self.assertEqual(m.word(g+124),0) # Stock callback never sends accept.
        m.stock_context=False;m.pump();m.stock_context=True
        self.assertEqual(m.sent[-1][:9],P(0x3e1d)+P(0x60000001)+b'\1')
        self.assertEqual(m.delegated_owner,WORKER);self.assertFalse(getattr(m,'forwarded',[]))
        self.assertEqual(m.word(g+124),1);n=len(m.sent)
        self.assertEqual(m.call('policy_trampoline',target,device),0)
        self.assertEqual(m.word(g+128),1);self.assertEqual(len(m.sent),n)
        m.stock_context=False;m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.assertEqual(m.word(target),0x444a87ec)
        self.connection(1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],1)
        tag=0x60000001;peer=b'abcdef'
        self.native(P(0x3e90)+P(tag)+bytes(4))
        self.native((P(0x3e92)+P(tag)+peer+struct.pack('<H',0x234)).ljust(32,b'\0'))
        self.assertEqual(m.state()[21],3);self.assertEqual(m.sent[-1][:4],P(0x3df4))
        self.native((P(0x3e96)+P(tag)+peer+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
        self.assertEqual(m.sent[-1],struct.pack('<III',0x3df3,0x4b400020,0x220001))
        self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
        self.native((P(0x3e94)+P(0x4340002c)+P(0x220001)).ljust(16,b'\0'))
        m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0);self.assertFalse(m.allocations)
    def test_gate_preserves_stock_policy_for_foreign_peer_competing_owner_and_missing_pending(self):
        g,target,device=self.gate_fixture();m=self.m;n=len(m.sent)
        m.getter_peer=b'ghijkl';self.assertEqual(m.call('policy_trampoline',target,device),123)
        m.getter_peer=b'abcdef';m.u.mem_write(0x4c04b580,P(0))
        self.assertEqual(m.call('policy_trampoline',target,device),123);self.assertEqual(m.word(g+136),5)
        m.u.mem_write(0x4c04b580,P(0x4c05c800));m.u.mem_write(0x4c05c710,P(12345)+P(99)+P(0))
        self.assertEqual(m.call('policy_trampoline',target,device),123);self.assertEqual(m.word(g+136),4)
        self.assertEqual(len(m.sent),n);self.assertEqual(m.word(g+124),0)
        m.stock_context=False;self.connection(1);self.stop()
    def test_gate_resolves_stock_tag_after_reboot_without_accepting_a_third_subscriber(self):
        g,target,device=self.gate_fixture();m=self.m
        m.u.mem_write(0x4c05c704,P(107))
        self.assertEqual(m.call('policy_trampoline',target,device),0)
        m.stock_context=False;m.pump()
        self.assertEqual(m.word(g+140),107);self.assertEqual(m.word(g+124),1)
        self.assertFalse(getattr(m,'forwarded',[]))
    def test_gate_pins_discovered_tag_for_its_lifetime(self):
        g,target,device=self.gate_fixture();m=self.m
        m.u.mem_write(g+140,P(109));m.u.mem_write(0x4c05c704,P(107))
        self.assertEqual(m.call('policy_trampoline',target,device),123)
        self.assertEqual(m.word(g+136),4);self.assertEqual(m.word(g+124),0)
    def test_gate_allocation_failure_falls_back_without_owning_link(self):
        g,target,device=self.gate_fixture();m=self.m;m.fail_intent_alloc=True;n=len(m.sent)
        self.assertEqual(m.call('policy_trampoline',target,device),123)
        self.assertEqual(m.word(g+136),7);self.assertEqual(m.word(g+124),0);self.assertEqual(len(m.sent),n)
        m.stock_context=False;self.connection(1);self.stop()
    def test_queued_accept_allocation_failure_has_no_retry_loop(self):
        g,target,device=self.gate_fixture();m=self.m;m.fail_accept_alloc=True;n=len(m.sent)
        self.assertEqual(m.call('policy_trampoline',target,device),0)
        m.stock_context=False;m.pump()
        self.assertEqual(m.word(g+136),7);self.assertEqual(m.word(g+124),0)
        self.assertEqual(len(m.sent),n);self.assertFalse(getattr(m,'forwarded',[]))
        self.assertEqual(m.word(g+144),0)
        self.connection(1);self.stop()
    def test_pending_retry_waits_for_old_failure_then_uses_distinct_tag(self):
        g,target,device=self.gate_fixture();m=self.m
        m.call('policy_trampoline',target,device);m.stock_context=False;m.pump()
        self.assertEqual(m.state()[21],1);self.assertEqual(m.word(g+124),1)
        # Same pending pointer may be reused by the native allocator.
        m.stock_context=True;m.call('policy_trampoline',target,device)
        m.stock_context=False;m.pump();self.assertEqual(m.word(g+124),1)
        self.native(P(0x3e90)+P(0x60000001)+bytes([1,32,0,0]))
        self.assertEqual(m.word(g+124),2);self.assertEqual(m.state()[21],1)
        self.assertEqual(m.sent[-1][:9],P(0x3e1d)+P(0x60000002)+b'\1')
        self.native(P(0x3e90)+P(0x60000001)+bytes([1,32,0,0]))
        self.assertEqual(m.state()[21],1) # Old attempt cannot close new one.
        self.native((P(0x3e92)+P(0x60000002)+b'abcdef'+struct.pack('<H',8)).ljust(32,b'\0'))
        self.assertEqual(m.state()[21],2);self.assertEqual(m.state()[23],8)
    def test_queued_request_rechecks_pending_pointer_before_acceptance(self):
        g,target,device=self.gate_fixture();m=self.m
        m.call('policy_trampoline',target,device);m.u.mem_write(0x4c04b580,P(0))
        m.stock_context=False;m.pump()
        self.assertEqual(m.word(g+124),0);self.assertEqual(m.word(g+144),0)
        self.assertEqual(m.word(g+136),5)
    def test_retry_after_native_ffff_failure_completion_is_not_suppressed(self):
        g,target,device=self.gate_fixture();m=self.m
        m.call('policy_trampoline',target,device);m.stock_context=False;m.pump()
        self.native(P(0x3e90)+P(0x60000001)+bytes(4))
        m.stock_context=True;m.call('policy_trampoline',target,device)
        m.stock_context=False;m.pump();self.assertEqual(m.word(g+124),1)
        self.native((P(0x3e96)+P(0x60000001)+b'abcdef'+struct.pack('<HB',0xffff,32)).ljust(20,b'\0'))
        self.assertEqual(m.word(g+124),2)
        self.assertEqual(m.sent[-1][:9],P(0x3e1d)+P(0x60000002)+b'\1')
    def test_late_subscription_ack_after_module_erased_is_removed(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.assertEqual(m.sent[-1][:4],P(0x3dcb))
        m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.sent[-1][:4],P(0x3dcb));self.assertEqual(m.sent[-1][8],1)
        self.assertEqual(m.state()[6],1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
    def test_incoming_observer_checks_sender_tag_peer_and_exclusive_subscription(self):
        self.listen();m=self.m;peer=b'abcdef'
        self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+peer+bytes([7,33])+bytes(8))
        table=DATA+4096
        m.u.mem_write(table,P(WORKER)+P(0x434b0002)+P(0))
        m.u.mem_write(0x4c0ab0cc+0xa5*4,P(table))
        incoming=P(0x3e91)+P(0x434b0002)+peer+b'\x02\0'
        self.native(incoming,0xaaa);m.command(5)
        self.assertEqual(m.word(MESSAGE+72+22*4),0)
        self.native(P(0x3e91)+P(0x434b0003)+peer+b'\x02\0');m.command(5)
        self.assertEqual(m.word(MESSAGE+72+22*4),0)
        before=len(m.sent);self.native(incoming);m.command(5)
        self.assertEqual(m.word(MESSAGE+72+21*4),2)
        self.assertEqual(m.word(MESSAGE+72+22*4),1)
        self.assertEqual(m.word(MESSAGE+72+23*4),0x302)
        self.assertEqual(len(m.sent),before) # Never accepts the global pending request.
        m.u.mem_write(table+8,P(0x9876)+P(0x1111)+P(0))
        m.command(6)
        self.assertEqual(m.word(MESSAGE+72+21*4),2)
        self.assertEqual(m.word(MESSAGE+72+22*4),WORKER)
        self.assertEqual(m.word(MESSAGE+72+24*4),0x9876)
        self.assertEqual(m.word(MESSAGE+72+28*4),0)
        self.native(P(0x3e91)+P(0x434b0002)+b'ghijkl'+b'\x02\0');m.command(5)
        self.assertEqual(m.word(MESSAGE+72+23*4),2)
        self.stop()
    def test_unsubscribe_error_retains_worker_without_retry_loop(self):
        self.listen();m=self.m;m.command(2);m.pump();m.reply(0x3ec9,tag=0x4340002c)
        before=len(m.sent)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes([7,0,0,0]),0xaaa)
        self.assertEqual(m.state()[6],1);self.assertEqual(m.state()[2],7)
        self.assertEqual(len(m.sent),before)
    def test_sco_owner_drains_late_connect_after_module_destruction(self):
        self.listen();m=self.m;self.connection(0)
        self.last_command();self.reply('\r\n+BRSF: 0\r\nOK\r\n')
        self.last_command();self.reply('\r\n+CIND: ("call",(0,1)),("callsetup",(0-3)),("callheld",(0-2))\r\nOK\r\n')
        self.last_command();self.reply('\r\n+CIND: 0,0,0\r\nOK\r\n')
        self.last_command();self.reply('\r\nOK\r\n')
        peer=b'abcdef';record=0x4c04b408
        self.native(struct.pack('<4I',0x3e8e,0x4340002c,0x12345678,0x220001)+peer+bytes([7,33])+bytes(8))
        m.u.mem_write(record+20,peer+struct.pack('<HH',0x123,0xffff))
        m.command(3);m.pump();self.assertEqual(m.state()[21],1)
        self.assertEqual(m.sent[-1][:4],P(0x3df1))
        m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.connection(1)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],1)
        tag=0x53400020
        self.native(P(0x3e8f)+P(tag)+bytes(4))
        self.native((P(0x3e92)+P(tag)+peer+struct.pack('<H',0x234)).ljust(32,b'\0'))
        self.assertEqual(m.state()[21],3);self.assertEqual(m.sent[-1][:4],P(0x3df4))
        self.native((P(0x3e96)+P(tag)+peer+struct.pack('<HB',0x234,0x13)).ljust(20,b'\0'))
        self.assertEqual(m.sent[-1],struct.pack('<III',0x3df3,0x4b400020,0x220001))
        self.native((P(0x3e94)+P(0x4340002c)+P(0x220001)).ljust(16,b'\0'))
        self.assertEqual(m.state()[0],3) # Still draining disconnect ACK.
        self.native(P(0x3e93)+P(0x4b400020)+bytes(4))
        m.reply(0x3ec9,tag=0x4340002c)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertFalse(m.allocations)
    def test_cancel_pending_default_removal_after_module_erased(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);m.reply(tag=0x4340002c)
        self.assertEqual(m.state()[0],6)
        m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.native(struct.pack('<III',0x3ec4,0x43400028,0))
        m.reply(0x3ec9,tag=0x4340002c)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertFalse(m.allocations)
    def test_service_negotiation_over_native_data_frames(self):
        self.listen();m=self.m;self.connection(0)
        self.assertEqual(self.last_command(),b'AT+BRSF=0\r')
        self.reply('\r\n+BRSF: 0\r\nOK\r\n')
        self.assertEqual(self.last_command(),b'AT+CIND=?\r')
        self.reply('\r\n+CIND: ("call",(0,1)),("callsetup",(0-3)),("callheld",(0-2))\r\nOK\r\n')
        self.assertEqual(self.last_command(),b'AT+CIND?\r')
        self.reply('\r\n+CIND: 0,0,0\r\nOK\r\n')
        self.assertEqual(self.last_command(),b'AT+CMER=3,0,0,1\r')
        self.reply('\r\nOK\r\n')
        self.assertEqual(m.state()[16:18],(5,0));self.assertEqual(m.state()[20],1)
        self.connection(1);self.stop()
    def test_cancel_pending_attribute_drains_after_module_erased(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);m.reply(tag=0x4340002c)
        for i in range(3):self.native(struct.pack('<III',0x3ec4,0x43400028+i,0))
        m.event(3);m.u.mem_write(CODE,bytes(65536));m.pump()
        self.native(struct.pack('<III',0x3ec5,0x43400020,0))
        m.reply(0x3ec9,tag=0x4340002c)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[6],0);self.assertEqual(m.state()[8],0)
        self.assertFalse(m.allocations)
    def test_unknown_attribute_error_removes_without_publish(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);m.reply(tag=0x4340002c)
        for i in range(3):self.native(struct.pack('<III',0x3ec4,0x43400028+i,0))
        self.native(struct.pack('<III',0x3ec5,0x43400020,3))
        self.assertEqual(m.state()[0],4);m.reply(0x3ec9,tag=0x4340002c)
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa)
        self.assertEqual(m.state()[0],0);self.assertEqual(m.state()[6],0)
    def test_reject_foreign_attribute_response(self):
        self.launch();m=self.m;m.command(1);m.pump()
        self.native(P(0x3dd1)+P(0x434b0002)+bytes(4),0xaaa);m.reply(tag=0x4340002c)
        for i in range(3):self.native(struct.pack('<III',0x3ec4,0x43400028+i,0))
        p=m.allocate(12,0x3ec3,0x111);m.u.mem_write(p,struct.pack('<III',0x3ec5,0x43400020,0));m.queue.append(p);m.pump()
        self.assertEqual(m.state()[19],0)
    def test_peer_events_bind_to_service_and_authenticated_sender(self):
        self.listen();m=self.m
        # Service registration uses tag +6 and the original test allocator's handle.
        # Handle from WorkerMachine.reply registration fixture.
        service=0x12345678
        b=struct.pack('<4I',0x3e8e,0x4340002c,service,0x220001)+b'abcdef'+bytes([7,33])+bytes(8)
        p=m.allocate(len(b),0x3e8e,0x111);m.u.mem_write(p,b);m.queue.append(p);m.pump()
        self.assertEqual(m.state()[24],0)
        self.native(b)
        self.assertEqual(m.state()[24:29],(0x220001,0x64636261,0x6665,1,0))
        self.native(b);self.assertEqual(m.state()[27],1)
        close=struct.pack('<III',0x3e94,0x4340002c,0x220001)+bytes([0,0,0x13,0])
        self.native(close);self.assertEqual(m.state()[24],0);self.assertEqual(m.state()[28],1)
        m.command(0)
        self.assertEqual(m.word(MESSAGE+68),128)
        self.assertEqual(m.word(MESSAGE+72+116),WORKER)
        self.stop()
    def test_no_call_commands_on_unsolicited_ring(self):
        self.listen();self.connection(0);before=len(self.m.sent)
        self.reply('RING\r\n');self.assertEqual(self.last_command(),b'AT+BRSF=0\r')
        self.assertEqual(len(self.m.sent),before+1) # native consumed-credit ACK only
        self.connection(1);self.stop()

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,
        'original_DTE_and_SDP_code_executed':True,'module_erased_with_attribute_pending':True,
        'launcher_sha256':sha((OUT/'capsule.ram').read_bytes()),'hardware_verified':False},indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())
