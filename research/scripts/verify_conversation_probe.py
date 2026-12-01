"""Execute compiled screen/controller with mocked firmware services; no USB.

Exact stock recorder wrappers are separately exercised by
verify_recorder_lifecycle.py. This test checks our state and cancellation.
"""
import json,re,struct
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_HOOK_CODE
from unicorn.arm_const import *
from build_conversation_probe import ROOT,OUT,BASE,sha

plan=json.loads((OUT/'plan.json').read_text());names=plan['symbols'];code=(OUT/'ConversationProbe.bin').read_bytes()
assert sha(code)==plan['code_sha256']
source=(ROOT/'native/conversation_probe.c').read_text()
api={int(a,16)&~1:name for name,a in re.findall(r'#define (\w+) FN\((0x[0-9a-f]+),',source)}
virtual={0xa4:('PLAY',0x106100),0xa8:('PLAY_STOP',0x106104),0xd0:('VOLUME_SET',0x106108),0xd4:('VOLUME_GET',0x10610c)}
api.update({address:name for name,address in virtual.values()})
APP,GUI,REC,AUDIO,CTX,SP,STOP=0x100000,0x101000,0x102000,0x103000,0x104000,0x10f000,0x110000
P=lambda v:struct.pack('<I',v)

def check(scenario):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    for page in sorted({BASE&~4095,(BASE+len(code)-1)&~4095,*[a&~4095 for a in api if not 0x100000<=a<0x111000]}):u.mem_map(page,4096)
    u.mem_map(0x100000,0x11000);u.mem_write(BASE,code)
    u.mem_write(AUDIO,P(0x106000))
    for slot,(_,address) in virtual.items():u.mem_write(0x106000+slot,P(address|1))
    calls=[];texts={};timers={};ids=[100];session=[False];recording=[False];playing=[False];rec_live=[False]
    title=[0];visible=[];volume=[25];controller=[1 if scenario=='controller_already_disabled' else 0]
    original_controller=controller[0];gain_reads=[0];stop_pending=[False]
    def wide(p):
        b=bytearray()
        for i in range(100):
            v=bytes(u.mem_read(p+i*2,2))
            if v==b'\0\0':return b.decode('utf-16le')
            b.extend(v)
        raise AssertionError('unterminated string')
    def words(p,n):return struct.unpack('<'+'I'*n,u.mem_read(p,n*4))
    def hook(m,address,size,_):
        if address not in api:return
        name=api[address];r=[m.reg_read(x) for x in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)]
        calls.append(name);result=0;sp=m.reg_read(UC_ARM_REG_SP)
        if name=='ALLOC':assert r[:3]==[96,1,5];result=APP
        elif name=='FIND_BOOK':
            if r[0]==0x455cba29:
                result=0 if scenario=='no_volume_controller' else 0x105000
                if result:m.mem_write(result+32,bytes([controller[0]]))
            else:assert r[0]==names['is_ours']|1;result=0
        elif name=='CREATE_BOOK':
            assert r[:3]==[APP,names['on_close']|1,names['base_page']]
            assert words(sp,2)==(0xffffffff,0);m.mem_write(APP+4,P(r[1]));result=1
        elif name=='GOTO':assert r[:2]==[APP,names['main_page']]
        elif name=='LIST':assert r[:2]==[APP,0];result=GUI
        elif name=='TEXT':
            ids[0]+=1;result=ids[0];texts[result]=wide(r[0]);assert r[1:3]==[0,65535]
        elif name=='TEXT_FREE':assert r[0] in texts;texts.pop(r[0])
        elif name=='TITLE':
            assert r[0]==GUI and r[1] in texts
            if title[0]:texts.pop(title[0])
            title[0]=r[1];visible.append(texts[r[1]])
        elif name=='KEY':assert r[:3] in ([GUI,0xfc0,names['end_key']|1],[GUI,0xfaf,names['end_key']|1])
        elif name=='DELETE_FILE':assert wide(r[0])=='/usb/audio' and wide(r[1])=='codex-native-probe.amr'
        elif name=='REC_NEW':rec_live[0]=True;result=REC
        elif name=='ACQUIRE':
            assert r[0]==REC
            if scenario=='acquire_failure':result=1
            else:session[0]=True
        elif name=='ACQUIRED':assert r[:2]==[REC,CTX];result=1 if scenario=='event_failure' else 0
        elif name=='RECORD':
            assert r[0]==REC and session[0] and r[3]==65536
            assert wide(r[1])=='codex-native-probe.amr' and wide(r[2])=='/usb/audio'
            if scenario=='record_failure':result=1;session[0]=False
            else:recording[0]=True
        elif name=='REC_STOP':assert r[0]==REC and recording[0];recording[0]=False;stop_pending[0]=True
        elif name=='REC_END':
            assert r[0]==REC and session[0]
            assert not stop_pending[0] or scenario=='stop_timeout'
            stop_pending[0]=False;session[0]=False
        elif name=='REC_FREE':assert r[0]==REC and rec_live[0] and not session[0];rec_live[0]=False
        elif name=='AUDIO':result=AUDIO
        elif name=='VOLUME_GET':
            assert r[:2]==[AUDIO,3];m.mem_write(r[2],bytes([volume[0]]))
            if scenario=='volume_get_failure':result=0x80000001
        elif name=='VOLUME_SET':
            assert r[:2]==[AUDIO,3] and r[2] in (25,30)
            if scenario=='volume_set_failure' and r[2]==30:result=0x80000001
            else:volume[0]=r[2]
        elif name=='VOLUME_CONTROL':assert r[0] in (0,1);controller[0]=r[0]
        elif name=='SESSION_GAIN':
            assert r[0]==42 and playing[0];gain_reads[0]+=1
            if scenario=='no_gain_samples' or (scenario=='handle_finished' and gain_reads[0]>20):result=0x80000080
            else:
                gain=-96 if scenario=='gain_reset' and gain_reads[0]>1 else -9
                m.mem_write(r[1],bytes([gain&255]));m.mem_write(r[2],b'\x03')
                if scenario=='media_reset' and gain_reads[0]>1:volume[0]=18
        elif name=='SILENT':result=0
        elif name=='PLAY':
            assert volume[0]==30 and (scenario=='no_volume_controller' or controller[0]==1)
            assert r==[AUDIO,0,0x30d6,0] and not stop_pending[0]
            path,speaker,out=words(sp,3);assert wide(path)=='/usb/audio/codex-native-probe.amr' and speaker==0
            if scenario=='play_failure':result=0x80000001
            else:m.mem_write(out,P(42));playing[0]=True
        elif name=='PLAY_STOP':assert r[:2]==[AUDIO,42] and playing[0];playing[0]=False
        elif name=='TIMER':
            assert r[1:3]==[names['tick']|1,APP] and r[0] in (250,1000,5000)
            ids[0]+=1;result=ids[0];timers[result]=r[0]
        elif name=='KILL':
            tid=struct.unpack('<H',m.mem_read(r[0],2))[0];assert tid in timers;timers.pop(tid);m.mem_write(r[0],b'\0\0')
        elif name=='GUI_FREE':
            assert r[0]==GUI;texts.pop(title[0]);title[0]=0
        elif name in ('LIST_COUNT','SHOW'):assert r[0]==GUI
        elif name=='CLOSE_BOOK':assert r[0]==APP
        else:raise AssertionError(name)
        for reg in (UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_R12):m.reg_write(reg,0xdeadbeef)
        m.reg_write(UC_ARM_REG_R0,result);m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    u.hook_add(UC_HOOK_CODE,hook)
    def call(name,*args):
        u.reg_write(UC_ARM_REG_SP,SP);u.reg_write(UC_ARM_REG_LR,STOP|1)
        for reg,v in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),args):u.reg_write(reg,v)
        u.emu_start(names[name]|1,STOP,count=10000)
        assert u.reg_read(UC_ARM_REG_PC)==STOP and u.reg_read(UC_ARM_REG_SP)==SP
    def tick():
        tid=struct.unpack('<H',u.mem_read(APP+48,2))[0];assert tid in timers;timers.pop(tid);call('tick',tid,APP)
    def stop_event(raw=False):
        stop_pending[0]=False;recording[0]=False
        if raw:
            u.mem_write(CTX,struct.pack('<HH',0x37ab,3));call('raw_audio_event',CTX,APP)
        else:call('record_stopped',CTX,APP)
    def close():
        before=calls.count('CLOSE_BOOK');call('end_key',APP,GUI)
        if calls.count('CLOSE_BOOK')==before:
            # Back must wait for acquire/stop completion; no early REC_END.
            if session[0] and not stop_pending[0]:call('acquired',CTX,APP)
            elif stop_pending[0]:stop_event()
        assert calls.count('CLOSE_BOOK')==before+1
        call('on_close',APP)
        assert not session[0] and not recording[0] and not playing[0] and not rec_live[0]
        assert not timers and not texts and not stop_pending[0]
        assert volume[0]==25 and controller[0]==original_controller
        assert 'FREE' not in calls
    call('conversation_entry',CTX);call('enter',0,APP)
    assert visible[0]=='Starting microphone'
    if scenario in ('end_open','acquire_failure'):close()
    elif scenario=='acquire_timeout':tick();close()
    else:
        if scenario=='raw_complete':
            # Unrelated subtype must neither start recording nor consume the event.
            u.mem_write(CTX,struct.pack('<HH',0x37ac,15));call('raw_audio_event',CTX,APP)
            assert not recording[0]
            u.mem_write(CTX,struct.pack('<HH',0x37ac,16));call('raw_audio_event',CTX,APP)
            assert recording[0]
            # Duplicate converted event must not start a second recorder.
            n=calls.count('RECORD');call('acquired',CTX,APP);assert calls.count('RECORD')==n
        else:call('acquired',CTX,APP)
        if scenario in ('end_record','event_failure','record_failure'):close()
        else:
            if scenario=='natural_stop':stop_event()
            else:
                tick()
                assert stop_pending[0] and rec_live[0] and session[0]
                assert not playing[0] and visible[-1]=='Stopping microphone'
                if scenario=='unrelated_stop':
                    u.mem_write(CTX,struct.pack('<HH',0x37ab,4));call('raw_audio_event',CTX,APP)
                    assert stop_pending[0] and rec_live[0] and not playing[0]
                if scenario=='stop_timeout':
                    tick();assert visible[-1]=='Recorder stop timeout' and not playing[0];close()
                    return {'scenario':scenario,'passed':True,'calls':calls,'visible_titles':visible}
                if scenario=='end_stopping':
                    close();return {'scenario':scenario,'passed':True,'calls':calls,'visible_titles':visible}
                stop_event(raw=scenario=='raw_complete')
                ends=calls.count('REC_END');call('record_stopped',CTX,APP);assert calls.count('REC_END')==ends
            if scenario=='end_settle':close()
            else:
                tick()
                if scenario in ('end_play','play_failure','volume_get_failure','volume_set_failure'):close()
                else:
                    for _ in range(32):tick()
                    assert not timers
                    close()
    if scenario in ('complete','raw_complete'):
        assert visible[:5]==['Starting microphone','Speak now (5 sec)','Stopping microphone','Preparing playback','Playing: gain test']
        assert visible[5:-1]==['G-9 V30 C3 S0']*32 and visible[-1]=='G-9/-9 V30/30'
    if scenario=='gain_reset':assert visible[-1]=='G-96/-9 V30/30'
    if scenario=='media_reset':assert visible[-1]=='G-9/-9 V18/30'
    if scenario=='no_gain_samples':assert visible[-1]=='No gain samples'
    if scenario=='handle_finished':assert visible[-1]=='G-9/-9 V30/30' and gain_reads[0]==32
    if scenario=='acquire_timeout':assert visible[-1]=='Microphone timeout'
    return {'scenario':scenario,'passed':True,'calls':calls,'visible_titles':visible}

cases=[check(s) for s in ('complete','raw_complete','controller_already_disabled','no_volume_controller',
    'volume_get_failure','volume_set_failure','end_open','end_record','end_settle','end_play',
    'acquire_failure','acquire_timeout','event_failure','record_failure','play_failure',
    'gain_reset','media_reset','no_gain_samples','handle_finished','stop_timeout','end_stopping','natural_stop','unrelated_stop')]
report={'code_sha256':sha(code),'cases':cases,'firmware_services_mocked':True,'hardware_verified':False}
(OUT/'emulation.json').write_text(json.dumps(report,indent=2)+'\n')
print('Conversation controller:',len(cases),'cases passed; firmware services mocked.')
