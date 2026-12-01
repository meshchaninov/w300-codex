"""Offline execution of exact W300 stock recorder lifecycle wrappers.

COM objects, heap and audio backend are mocked; no microphone/USB is used.
This verifies argument/layout and cleanup expectations for an owned native UI,
not actual recording, filesystem completion or asynchronous event delivery.
"""
import json
import struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import *
from se_mod import preflight
from verify_main import MAIN,blocks

ROOT=Path(__file__).resolve().parents[1]
B=0x44140000
preflight()
raw=b''.join(d for _,d,_ in blocks(MAIN.read_bytes()))
P=lambda n:struct.pack('<I',n)
CTX=0x102000
EVENT=0x104000
NAME=0x105000
FOLDER=0x106000
STOP=0x110000
SP=0x10f000
STUB=0x100800
objects={'audio_factory':0x100000,'audio':0x100080,'input':0x100100,
    'output':0x100180,'manager':0x100200,'factory':0x100280,'recorder':0x100300}

def run_case(failure):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    u.mem_map(B,(len(raw)+4095)&~4095);u.mem_write(B,raw)
    u.mem_map(0x100000,0x11000);u.mem_map(0x4c0b9000,4096)
    calls=[];refs={'audio':0,'input':0,'output':0,'factory':0,'recorder':0}
    session=[False];allocated=[False];recording=[False]
    dispatch={};next_stub=STUB
    def stub(label):
        nonlocal next_stub
        a=next_stub;next_stub+=4;dispatch[a]=label
        u.mem_write(a,b'\x70\x47');return a|1
    for label,addr in objects.items():
        table=0x107000+list(objects).index(label)*256
        u.mem_write(addr,P(table))
        for slot in (8,12):u.mem_write(table+slot,P(stub((label,'retain' if slot==8 else 'release'))))
    def method(obj,slot,name):
        t=struct.unpack('<I',u.mem_read(objects[obj],4))[0];u.mem_write(t+slot,P(stub((obj,name))))
    method('audio_factory',16,'create');method('audio',0xb0,'acquire');method('audio',0xbc,'end')
    method('manager',32,'create_factory');method('factory',40,'create_recorder')
    for slot,name in ((16,'open'),(24,'start'),(28,'stop')):method('recorder',slot,name)
    u.mem_write(0x4c0b9128,P(objects['audio_factory']))
    u.mem_write(NAME,'codex-native-probe.amr\0'.encode('utf-16le'))
    u.mem_write(FOLDER,'/usb/audio\0'.encode('utf-16le'))
    def words(at,n):return struct.unpack('<'+'I'*n,u.mem_read(at,4*n))
    def wide(at):
        v=bytearray()
        for i in range(128):
            c=bytes(u.mem_read(at+2*i,2))
            if c==b'\0\0':return v.decode('utf-16le')
            v.extend(c)
        raise AssertionError('path not bounded')
    def hook(m,a,size,_):
        r=[m.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        stack=m.reg_read(UC_ARM_REG_SP)
        if a==0x453dc168:
            assert r[:3]==[1032,1,5];allocated[0]=True;result=CTX
        elif a==0x453dce9c:
            assert r[0]==CTX and allocated[0];allocated[0]=False;result=0
        elif a==0x450235b4:result=objects['manager']
        elif a in (0x45391128,0x453910e8):result=0
        elif a in dispatch:
            obj,method_name=dispatch[a];assert r[0]==objects[obj]
            calls.append((obj,method_name));result=0
            if method_name=='retain':refs[obj]+=1
            elif method_name=='release':
                refs[obj]-=1;assert refs[obj]>=0,(failure,obj,refs)
            elif method_name=='create':
                assert r[1]==CTX;m.mem_write(CTX,P(objects['audio']));refs['audio']+=1
            elif method_name=='acquire':
                assert r[1:]==[0,0x37ac,0]
                assert words(stack,6)==(1,0,0,0,5000,CTX+4)
                if failure=='acquire':result=0x80000001
                else:session[0]=True;m.mem_write(CTX+4,P(42))
            elif method_name=='end':
                assert r[1]==42 and session[0];session[0]=False
            elif method_name=='create_factory':
                assert r[1]==0x443de31c
                if failure=='factory':result=0x80000001
                else:m.mem_write(r[3],P(objects['factory']));refs['factory']+=1
            elif method_name=='create_recorder':
                assert r[1]==CTX+16
                m.mem_write(r[1],P(objects['recorder']));refs['recorder']+=1
            elif method_name=='open':
                assert r[1:]==[0,0x37ab,0]
                path,limit,input_obj,format_id=words(stack,4)
                assert wide(path)=='/usb/audio/codex-native-probe.amr'
                assert (limit,input_obj,format_id)==(65536,objects['input'],7)
                if failure=='open':result=0x80000001
            elif method_name=='start':
                if failure=='start':result=0x80000001
                else:recording[0]=True
            elif method_name=='stop':assert recording[0];recording[0]=False
            else:raise AssertionError(method_name)
        else:return
        for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(reg,0xdeadbeef)
        m.reg_write(UC_ARM_REG_R0,result);m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    def call(entry,*args):
        u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
        for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(reg,v)
        u.emu_start(entry|1,STOP,count=50000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
        return u.reg_read(UC_ARM_REG_R0)
    assert call(0x45000bbc)==CTX
    acquire=call(0x45000938,CTX)
    assert acquire==(1 if failure=='acquire' else 0)
    if not acquire:
        u.mem_write(EVENT+44,P(0x80000001 if failure=='event' else 0)+P(objects['input'])+P(objects['output']))
        status=call(0x45000970,CTX,EVENT)
        assert status==(1 if failure=='event' else 0)
        if not status:
            start=call(0x450009c0,CTX,NAME,FOLDER,65536)
            assert start==(1 if failure in ('factory','open','start') else 0)
            if not start:
                assert bytes(u.mem_read(CTX+20,1))==b'\x01'
                call(0x45000b2c,CTX)
                call(0x45000b44,CTX)
            # Failed start already ends the session internally. Do NOT end it again.
        else:call(0x45000b44,CTX)
    call(0x45000c2c,CTX)
    assert not allocated[0] and not session[0] and not recording[0]
    assert all(n==0 for n in refs.values()),refs
    return {'failure':failure,'passed':True,'calls':calls}

cases=[run_case(f) for f in (None,'acquire','event','factory','open','start')]
report={'cases':cases,'real_stock_wrappers_executed':True,'audio_backend_mocked':True,
    'heap_and_com_mocked':True,'microphone_hardware_verified':False,
    'asynchronous_event_delivery_verified':False,
    'critical_lifecycle_note':'Recorder start failure already closes audio session; caller must not close it a second time. FreeBook frees BOOK after onClose; onClose must not free BOOK.'}
(ROOT/'reports/recorder-lifecycle-emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('Exact MAIN recorder lifecycle:',len(cases),'cases passed; audio/COM mocked.')
