"""Bounded native AT USB voice loop; no OBEX, incoming-file prompts, or flash writes.

The worker uses local Whisper, Codex CLI and the configured speech provider.
No microphone data leaves the Mac for transcription; only recognized text goes
into the Codex CLI. The voice session has its own history, separate from this chat.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import struct
import subprocess
import sys
import time
import zlib
from datetime import datetime,timezone
from at_channel_probe import Serial,payload,sony_ports
from voice_bridge import ROOT,WORK,SLOT,save_json,digest,transcribe,answer,synthesize
from usb_audio import validate_amr
MAGIC=0x32564443
CLOSED,RECORDING,WAITING,PLAYING,ERROR=range(5)

class Cancelled(Exception):pass

def allowed(command):
    if command in ('AT','AT+CGMI','AT+CGMR'):return True
    if len(command)>=256 or not re.fullmatch(r'AT\*ECODEX=[034567](?:,[0-9]{1,6})*',command):return False
    a=list(map(int,command.split('=')[1].split(',')))
    if a[0] in (0,3):return len(a)==1
    if len(a)<4 or not (1<=a[1]<=65535 and 1<=a[2]<=65535):return False
    if a[0]==7:return len(a)==4 and 1<=a[3]<=131072
    if len(a)<5:return False
    if a[0]==4:return len(a)==5 and 0<=a[3]<65536 and 1<=a[4]<=128 and a[3]+a[4]<=65536
    if a[0]==5:return len(a)==37 and 0<=a[3]<131072 and 1<=a[4]<=64 and a[3]+a[4]<=131072 and all(n<=65535 for n in a[5:])
    return len(a)==7 and 1<=a[3]<=131072 and all(n<=65535 for n in a[4:6]) and 500<=a[6]<=45000

class VoiceSerial(Serial):
    command_allowed=staticmethod(allowed)
    transaction_limit=20000
    def __init__(self,port,seconds=600):
        super().__init__(port);self.deadline=time.monotonic()+seconds;self.previous=0
    def query(self,command):
        if time.monotonic()>=self.deadline:raise TimeoutError('Bounded USB session expired')
        # One outstanding transaction, modest pacing, never retry ambiguous writes.
        time.sleep(max(0,.01-(time.monotonic()-self.previous)))
        try:return super().query(command)
        finally:self.previous=time.monotonic()

class Phone:
    def __init__(self,serial):self.serial=serial
    def raw_command(self,*args):return payload(self.serial.query('AT*ECODEX='+','.join(map(str,args))))
    def command(self,*args):
        reply=self.raw_command(*args)
        if args[0] not in (4,5,6):return reply
        if not re.fullmatch(r'\+ECODEX:Q,[0-9a-f]{8}',reply):raise ValueError('Native queue did not accept request')
        sequence=int(reply.split(',')[1],16)
        if not 1<=sequence<=131072:raise ValueError('Invalid native queue sequence')
        deadline=time.monotonic()+6
        while time.monotonic()<deadline:
            time.sleep(.025)
            reply=self.raw_command(7,args[1],args[2],sequence)
            if reply=='+ECODEX:7,B':continue
            if reply=='+ECODEX:7,E':raise RuntimeError('Screen refused queued file operation; stopped without retry')
            return reply
        raise TimeoutError('Screen queue did not complete within six seconds')
    def identify(self):
        self.serial.query('AT')
        if 'Sony Ericsson' not in self.serial.query('AT+CGMI'):raise ValueError('Wrong manufacturer')
        v=self.serial.query('AT+CGMR')
        if 'R4EA031' not in v or 'prgCXC1123260_GENERIC_JE' not in v:raise ValueError('Wrong firmware')
        version=self.command(0)
        if version=='+ECODEX:2,128,64':raise ValueError('Protocol 2 disabled after handset crash; firmware correction required')
        if version!='+ECODEX:3,128,64':raise ValueError('Corrected USB voice firmware is not installed')
    def state(self):
        p=self.command(3)
        if p=='+ECODEX:3,B':return None
        if not re.fullmatch(r'\+ECODEX:3,[0-9a-f]{64}',p):raise ValueError('Invalid state response')
        h=p.split(',')[1];v=[int(h[i:i+8],16) for i in range(0,64,8)]
        if v[0]!=MAGIC or v[7]!=zlib.crc32(struct.pack('<7I',*v[:7])):raise ValueError('State CRC mismatch')
        if not(1<=v[1]<=65535 and 1<=v[2]<=65535 and 0<=v[3]<=4):raise ValueError('Invalid state values')
        return dict(zip(('magic','sid','turn','state','size','crc','ms','check'),v))
    def active(self,expected):
        current=self.state()
        if current is None:raise Cancelled('Phone mailbox became unavailable')
        if any(current[k]!=expected[k] for k in ('sid','turn')) or current['state']!=WAITING:raise Cancelled('Phone ended or changed the turn')
        return current
    def download(self,state):
        size=state['size'];sid=state['sid'];turn=state['turn']
        if state['state']!=WAITING or not 100<=size<=65536:raise ValueError('Invalid recording size/state')
        data=bytearray()
        for off in range(0,size,128):
            n=min(128,size-off);prefix=f'+ECODEX:4,{sid:04x},{turn:04x},{off:08x},'
            p=self.command(4,sid,turn,off,n)
            if not p.startswith(prefix) or not re.fullmatch('[0-9a-f]{'+str(n*2)+'}',p[len(prefix):]):raise ValueError('Recording response mismatch')
            data.extend(bytes.fromhex(p[len(prefix):]))
        self.active(state)
        if zlib.crc32(data)!=state['crc']:raise ValueError('Recording CRC mismatch')
        meta=validate_amr(bytes(data))
        if not .5<=meta['duration_seconds']<=12:raise ValueError('Unexpected recording duration')
        return bytes(data),meta
    def upload(self,state,data,ms):
        if not 1<=len(data)<=131072 or not 500<=ms<=45000:raise ValueError('Reply too long for bounded prototype')
        self.active(state);sid=state['sid'];turn=state['turn']
        for off in range(0,len(data),64):
            block=data[off:off+64];words=struct.unpack('>32H',block.ljust(64,b'\0'))
            if self.command(5,sid,turn,off,len(block),*words)!=f'+ECODEX:5,{off+len(block):08x}':raise ValueError('Reply write mismatch; no retry')
        self.active(state);crc=zlib.crc32(data)
        if self.command(6,sid,turn,len(data),crc>>16,crc&65535,ms)!=f'+ECODEX:6,{len(data):08x},{crc:08x}':raise ValueError('Reply commit mismatch')
        return {'bytes':len(data),'crc32':crc,'sha256':digest(data),'duration_ms':ms}

def worker(directory,history):
    report={'status':'transcribing'};save_json(directory/'worker.json',report)
    question=transcribe(directory)
    report.update(status='answering',question=question);save_json(directory/'worker.json',report)
    answer(directory,question,history)
    report['status']='synthesizing';save_json(directory/'worker.json',report)
    meta=synthesize(directory)
    if meta['bytes']>131072 or meta['duration_seconds']>45:raise ValueError('Answer exceeds native reply slot')
    report.update(status='ready',reply=meta);save_json(directory/'worker.json',report)

def generate(phone,state,directory,history):
    command=[sys.executable,str(Path(__file__).resolve()),'--worker',str(directory),'--history',str(history)]
    start=time.monotonic();process=None
    with (directory/'worker.log').open('w') as log:
        try:
            process=subprocess.Popen(command,stdout=log,stderr=log,start_new_session=True)
            while process.poll() is None:
                if time.monotonic()-start>120:raise TimeoutError('Voice backend exceeded 120 seconds')
                time.sleep(1);phone.active(state)
            if process.returncode:raise RuntimeError('Voice backend failed; see '+str(directory/'worker.log'))
            phone.active(state)
        finally:
            if process is not None:
                # Kill the worker's own process group, including any unfinished CLI/TTS children.
                try:os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL);process.wait()
    return json.loads((directory/'worker.json').read_text())

def serve(phone,directory,turns,seconds):
    history=directory/'history.json';save_json(history,[])
    start=time.monotonic();seen=set();bound_sid=None;count=0;last=None
    while time.monotonic()-start<seconds:
        state=phone.state()
        if state:
            signature=(state['sid'],state['turn'],state['state'])
            if signature!=last:print('Phone state:',signature,flush=True);last=signature
            if bound_sid is not None and (state['sid']!=bound_sid or state['state']==CLOSED):print('Разговор завершён на телефоне.',flush=True);return
            if state['state']==ERROR:raise RuntimeError('Phone reported an error; inspect the screen')
            if bound_sid is None and state['state']==RECORDING:bound_sid=state['sid']
            if state['state']==WAITING and (state['sid'],state['turn']) not in seen:
                if count>=turns:print('Лимит пробного сеанса достигнут. Выйди кнопкой «Назад».',flush=True);return
                bound_sid=state['sid'];seen.add((bound_sid,state['turn']))
                turn_dir=directory/f'turn-{state["turn"]:05d}';turn_dir.mkdir(mode=0o700)
                report={'status':'downloading','state':state,'obex_used':False,'heard_on_phone':False}
                try:
                    data,meta=phone.download(state);(turn_dir/'input.amr').write_bytes(data)
                    report.update(recording={**meta,'sha256':digest(data)},status='processing');save_json(turn_dir/'status.json',report)
                    print('Реплика получена. Готовлю голосовой ответ.',flush=True)
                    ready=generate(phone,state,turn_dir,history)
                    data=(turn_dir/SLOT).read_bytes();ms=math.ceil(ready['reply']['duration_seconds']*1000)
                    report['reply']=phone.upload(state,data,ms)
                    report['status']='committed_waiting_for_playback';save_json(turn_dir/'status.json',report)
                    # Acknowledge actual PLAYING/next turn, rather than claiming the user heard it.
                    deadline=time.monotonic()+8
                    while time.monotonic()<deadline:
                        current=phone.state()
                        if current and current['sid']==bound_sid and ((current['turn']==state['turn'] and current['state']==PLAYING) or current['turn']>state['turn']):break
                        if current and (current['sid']!=bound_sid or current['state'] in (CLOSED,ERROR)):raise Cancelled('Phone ended before playback')
                        time.sleep(.5)
                    else:raise TimeoutError('Phone did not acknowledge automatic playback')
                    report['status']='phone_playback_started';count+=1
                    h=json.loads(history.read_text());h.append({'turn':state['turn'],'user':(turn_dir/'question.txt').read_text().strip(),'assistant':(turn_dir/'answer.txt').read_text().strip()});save_json(history,h)
                    print('Телефон начал воспроизведение ответа.',flush=True)
                    if count>=turns:
                        print('Пробный лимит ответов достигнут; после ответа нажми «Назад».',flush=True);return
                except BaseException as exc:
                    report.update(status='cancelled' if isinstance(exc,Cancelled) else 'failed',error=str(exc));raise
                finally:save_json(turn_dir/'status.json',report)
        time.sleep(1)
    raise TimeoutError('Voice session time limit reached')

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port');p.add_argument('--list-ports',action='store_true')
    p.add_argument('--turns',type=int,default=3);p.add_argument('--seconds',type=int,default=600)
    p.add_argument('--worker',type=Path);p.add_argument('--history',type=Path)
    a=p.parse_args()
    if a.worker:
        if not a.history:p.error('--worker requires isolated --history')
        worker(a.worker,a.history);return
    if a.list_ports:print('\n'.join(sony_ports()));return
    if not a.port or not 1<=a.turns<=10 or not 30<=a.seconds<=900:p.error('Specify Sony AT --port; turns 1..10, seconds 30..900')
    directory=WORK/'usb-sessions'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');directory.mkdir(parents=True,mode=0o700)
    report={'status':'starting','obex_used':False,'port':a.port,'directory':str(directory)};serial=None
    print('Session:',directory,flush=True)
    try:
        serial=VoiceSerial(a.port,a.seconds);phone=Phone(serial);phone.identify()
        print('Канал готов. Открой Codex → USB conversation. «Назад» завершает разговор.',flush=True)
        serve(phone,directory,a.turns,a.seconds);report['status']='stopped_normally'
    except Cancelled as exc:report.update(status='cancelled_on_phone',reason=str(exc));print(str(exc),flush=True)
    except BaseException as exc:report.update(status='failed',error=str(exc));raise
    finally:
        try:
            if serial:serial.close()
        finally:
            report['usb_released']=True;save_json(directory/'session.json',report)
if __name__=='__main__':main()
