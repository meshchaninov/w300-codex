"""Test harness: compiled ARM code and real MAIN AT parser, mocked hardware/filesystem."""
import json, re, struct, zlib
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE,UC_PROT_ALL,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import *
from build_ram_loader import ROOT,OUT,BASE,TABLE,sha
from build_at_channel import MAIN_BASE,REGISTRY,COUNT
plan=json.loads((OUT/'plan.json').read_text());names=plan['symbols']
if 'service' not in names:
    clones=[v for k,v in names.items() if k.startswith('service.constprop.')]
    assert len(clones)==1
    names['service']=clones[0]
code=(OUT/'RamLoader.bin').read_bytes();assert sha(code)==plan['code_sha256']
main=(ROOT/'build/main.raw').read_bytes()
patched=bytearray(main);patched.extend(b'\xff'*(BASE+len(code)-MAIN_BASE-len(main)))
patched[BASE-MAIN_BASE:BASE-MAIN_BASE+len(code)]=code
patched[TABLE-MAIN_BASE:TABLE-MAIN_BASE+12]=bytes.fromhex(plan['table_new'])
STOP,SP,CTX,INNER,ERR,ARGS,SCRATCH,DESC,CTYPE=0x110000,0x10f000,0x100000,0x100100,0x100200,0x101000,0x102000,0x103000,0x104000
APP,GUI,REC,AUDIO,MENU=0x107000,0x108000,0x109000,0x10a000,0x10b000
P=lambda n:struct.pack('<I',n)
STATE='/usb/other/codex-usb-state.dat';READY='/usb/other/codex-usb-ready.dat'
INPUT='/usb/audio/codex-usb-input.amr';REPLY='/usb/audio/codex-usb-reply.mp3'
def link(sid=1,turn=1,state=2,data=b'',ms=0):
    b=struct.pack('<7I',0x32564443,sid,turn,state,len(data),zlib.crc32(data),ms)
    return b+P(zlib.crc32(b))

def string(u,p,wide=False):
    result=bytearray();unit=2 if wide else 1
    for i in range(4096):
        c=bytes(u.mem_read(p+i*unit,unit))
        if c==bytes(unit):return result.decode('utf-16le' if wide else 'ascii')
        result.extend(c)
    raise AssertionError('Unbounded string')

class Machine:
    def __init__(self):
        self.u=u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
        size=(len(patched)+4095)&~4095
        u.mem_map(MAIN_BASE,size,UC_PROT_ALL);u.mem_write(MAIN_BASE,bytes(patched))
        u.mem_protect(MAIN_BASE,size,UC_PROT_READ|UC_PROT_EXEC)
        u.mem_map(0x200000,0x20000);u.mem_map(0x100000,0x11000);u.mem_map(0x4c046000,4096)
        u.mem_map(0x4c0dd000,4096);u.mem_write(0x4c0dd954,P(123))
        u.mem_write(0x4c0462f4,P(CTYPE))
        for c in range(48,58):u.mem_write(CTYPE+c*2,struct.pack('<H',32))
        u.mem_write(CTX,P(INNER)+P(DESC)+bytes(8));u.mem_write(DESC,P(REGISTRY)+P(COUNT))
        source='\n'.join((ROOT/'native/ram'/p).read_text() for p in ('loader.c','firmware.h','transport.h','voice.c','../voice_files.h'))
        self.api={int(a,16)&~1:name for name,a in re.findall(r'#define (\w+) FN\((0x[0-9a-f]+),',source)}
        for n in ('PARSE','AT_END','CHANNEL','SEND','GET_ENV','SET_ENV'):self.api={a:v for a,v in self.api.items() if v!=n}
        virtual={0xa4:('PLAY',0x106100),0xa8:('PLAY_STOP',0x106104),0xd0:('VOLUME_SET',0x106108),0xd4:('VOLUME_GET',0x10610c)}
        u.mem_write(AUDIO,P(0x106000))
        for slot,(name,address) in virtual.items():u.mem_write(0x106000+slot,P(address|1));self.api[address]=name
        self.owner=123;self.set_env_ok=True;self.env=0;self.shared_address=0x200004;self.cache_calls=[];self.in_at=False;self.files={};self.fds={};self.fd=10;self.output=[];self.calls=[];self.fail=None
        self.visible=[];self.texts={};self.title=0;self.ids=100;self.timers={}
        self.volume=25;self.controller=0;self.session=False;self.recording=False;self.playing=False;self.rec=False;self.pending=False
        self.recorded=b'#!AMR\n'+bytes([0x3c])+bytes(31)*10
        u.hook_add(UC_HOOK_CODE,self.hook)
    def word(self,p):return struct.unpack('<I',self.u.mem_read(p,4))[0]
    def wide(self,p):return string(self.u,p,True)
    def hook(self,u,address,size,_):
        name=self.api.get(address)
        driver=(0x4414a068,0x44b9e440,0x44925bf0,0x44912454,0x4492cd2c,0x44912664,0x4492cd3c,0x44912698)
        if name is None and address not in driver:return
        r=[u.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        sp=u.reg_read(UC_ARM_REG_SP);result=0
        self.calls.append(name or hex(address))
        if self.in_at and name and name not in ('CURRENT_PROCESS','GET_BID'):raise AssertionError('Forbidden AT API: '+name)
        if address==0x4414a068:
            assert r[0] in (28,29) and r[1]==123 and string(u,r[2])=='codex_ram_host_v3'
            if r[0]==29:
                assert not self.in_at
                if self.set_env_ok:self.env=r[3];result=1
            else:result=self.env
        elif address==0x44b9e440:
            s=string(u,r[0]);assert s.isdecimal() and r[1:3]==[0,10];result=min(int(s),0xffffffff)
        elif address==0x44925bf0:
            assert r[0]==INNER and r[2]==1;u.mem_write(r[1],P(0x105000))
        elif address==0x44912454:assert r[0]==5;result=2
        elif address==0x44912664:
            assert r[0]==5 and r[2]<=320;self.output.append(bytes(u.mem_read(r[1],r[2])).decode());result=1
        elif address in driver:pass
        elif name in ('FSTAT','FOPEN'):
            assert not self.in_at, 'AT attempted a filesystem API'
            path=self.wide(r[0])+'/'+self.wide(r[1]);assert path in (STATE,READY,INPUT,REPLY)
            if name=='FSTAT':assert r[2]==0;result=0 if path in self.files else -1
            else:
                assert r[2] in (1,2,0x302) and r[3]==0x180 and self.word(sp)==0
                # Public _fopen adds CREATE even for READ. Test this quirk explicitly.
                self.files.setdefault(path,b'')
                if r[2]&0x200:self.files[path]=b''
                self.fd+=1;self.fds[self.fd]=[path,0,r[2]];result=self.fd
        elif name in ('FREAD','FWRITE','FSEEK','FCLOSE'):
            assert not self.in_at, 'AT attempted a filesystem API'
            path,pos,mode=self.fds[r[0]]
            if name=='FCLOSE':del self.fds[r[0]]
            elif name=='FSEEK':
                assert r[2] in (0,2);result=r[1]+(len(self.files[path]) if r[2]==2 else 0);self.fds[r[0]][1]=result
            elif name=='FREAD':
                data=self.files[path][pos:pos+r[2]];u.mem_write(r[1],data) if data else None
                result=len(data);self.fds[r[0]][1]+=result
            else:
                assert mode&2;data=bytes(u.mem_read(r[1],r[2]));result=len(data)
                if self.fail=='short_write':result=max(0,result-1);data=data[:result]
                old=self.files[path];self.files[path]=old[:pos]+data+old[pos+len(data):];self.fds[r[0]][1]+=result
        elif name=='CURRENT_PROCESS':result=222 if self.in_at else 111
        elif name=='GET_BID':assert r[0] in (111,222);result=self.owner
        elif name=='FREE':assert r[0]==self.shared_address
        elif name=='ALLOC':
            assert not self.in_at and r[1:3]==[1,5] and r[0] in (64,53696);result=APP if r[0]==64 else self.shared_address
        elif name=='FIND_BOOK':
            if r[0]==0x455cba29:result=0x105100;u.mem_write(result+32,bytes([self.controller]))
            else:assert r[0]==names['is_ours']|1
        elif name=='CREATE_BOOK':
            assert r[:3]==[APP,names['on_close']|1,names['base_page']];u.mem_write(APP+4,P(r[1]));result=1
        elif name=='GOTO':assert r[:2]==[APP,names['main_page']]
        elif name=='LIST':assert r[:2]==[APP,0];result=GUI
        elif name=='TEXT':self.ids+=1;result=self.ids;self.texts[result]=self.wide(r[0]);assert r[1:3]==[0,65535]
        elif name=='TITLE':
            assert r[0]==GUI
            if self.title:self.texts.pop(self.title)
            self.title=r[1];self.visible.append(self.texts[r[1]])
        elif name=='KEY':assert r[:3] in ([GUI,0xfc0,names['end_key']|1],[GUI,0xfaf,names['end_key']|1])
        elif name=='DELETE_FILE':
            assert self.wide(r[0])+'/'+self.wide(r[1])==INPUT;self.files.pop(INPUT,None)
        elif name in ('CACHE_CLEAN','CACHE_INVALIDATE','CACHE_DRAIN'):
            assert not self.in_at;self.cache_calls.append((name,r[:2]))
        elif name=='REC_NEW':self.rec=True;result=REC
        elif name=='ACQUIRE':assert r[0]==REC;self.session=True
        elif name=='ACQUIRED':assert r[0]==REC
        elif name=='RECORD':
            assert r[0]==REC and self.session and r[3]==65536
            assert self.wide(r[2])+'/'+self.wide(r[1])==INPUT;self.recording=True
        elif name=='REC_STOP':assert r[0]==REC and self.recording;self.recording=False;self.pending=True
        elif name=='REC_END':assert r[0]==REC and self.session and not self.pending;self.session=False
        elif name=='REC_FREE':assert r[0]==REC and self.rec and not self.session;self.rec=False
        elif name=='AUDIO':result=AUDIO
        elif name=='VOLUME_GET':assert r[:2]==[AUDIO,3];u.mem_write(r[2],bytes([self.volume]))
        elif name=='VOLUME_SET':assert r[:2]==[AUDIO,3] and r[2] in (25,30);self.volume=r[2]
        elif name=='VOLUME_CONTROL':self.controller=r[0]
        elif name=='PLAY':
            assert self.volume==30 and self.controller==1 and not self.session and not self.pending
            assert r==[AUDIO,0,0x30d6,0]
            assert self.wide(self.word(sp))==REPLY and self.word(sp+4)==0
            u.mem_write(self.word(sp+8),P(42));self.playing=True
        elif name=='PLAY_STOP':assert r[:2]==[AUDIO,42] and self.playing;self.playing=False
        elif name=='TIMER':
            assert r[1:3]==[names['tick']|1,APP] and 0<r[0]<=60000
            self.ids+=1;result=self.ids;self.timers[result]=r[0]
        elif name=='KILL':
            tid=struct.unpack('<H',u.mem_read(r[0],2))[0];self.timers.pop(tid);u.mem_write(r[0],b'\0\0')
        elif name=='GUI_FREE':assert r[0]==GUI;self.texts.pop(self.title);self.title=0
        elif name in ('LIST_COUNT','SHOW'):assert r[0]==GUI
        elif name=='CLOSE_BOOK':assert r[0]==APP
        else:raise AssertionError(name)
        for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):u.reg_write(reg,0xdeadbeef)
        u.reg_write(UC_ARM_REG_R0,result&0xffffffff);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    def run(self,entry,*args):
        u=self.u;saved=[UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11]
        for i,r in enumerate(saved):u.reg_write(r,0xcaf000+i)
        u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
        for r,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(r,v)
        u.emu_start(entry|1,STOP,count=20000000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
        assert all(u.reg_read(r)==0xcaf000+i for i,r in enumerate(saved))
        return u.reg_read(UC_ARM_REG_R0)
    def call(self,name,*args):return self.run(names[name],*args)
    def at(self,args,valid=True):
        inner=bytearray(32);struct.pack_into('<I',inner,4,ARGS);struct.pack_into('<I',inner,16,SCRATCH);inner[20]=4;inner[24]=5
        self.u.mem_write(INNER,bytes(inner));self.u.mem_write(ARGS,args.encode()+b'\0');self.u.mem_write(0x105000,b'*ECODEX=\0');self.output=[]
        self.in_at=True
        try:ret=self.run(0x44925851,CTX,ERR,ERR+4)
        finally:self.in_at=False
        assert ret==(2 if valid else 1),(args,ret,self.output)
        assert bytes(self.u.mem_read(ERR,1))==b'\0'
        assert bytes(self.u.mem_read(ERR+4,1))==(b'\0' if valid else b'\4')
        # A RAM voice upload may retain its MMI-owned file between RPC calls.
        # Filesystem hooks above still reject any access from the AT callback.
        return self.output[0] if valid else None
    def start(self):self.call('conversation_entry',MENU);self.call('enter',0,APP)
    def tick(self):
        tid=struct.unpack('<H',self.u.mem_read(APP+32,2))[0];self.timers.pop(tid);self.call('tick',tid,APP)
    def close(self):
        before=self.calls.count('CLOSE_BOOK');self.call('end_key',APP,GUI)
        assert self.calls.count('CLOSE_BOOK')==before+1
        self.call('on_close',APP)
        assert not self.timers and not self.texts
    def queued(self,args,expected=0):
        response=self.at(args);assert response.startswith('+ERAM:Q,')
        seq=int(response.split(',')[1],16);sid=int(args.split(',')[1])
        poll=f'7,{sid},{seq}';assert self.at(poll)=='+ERAM:B'
        self.call('service',APP)
        result=self.at(poll);assert result.startswith(f'+ERAM:R,{expected:08x},'),(args,result)
        return int(result.split(',')[2],16)
