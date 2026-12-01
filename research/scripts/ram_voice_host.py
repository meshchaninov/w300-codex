"""Voice conversation through resident RAM RPC and the existing Mac voice backend."""
import argparse,json,struct,time,zlib,hashlib
from datetime import datetime,timezone
from pathlib import Path
from ram_loader_host import RamPhone,RamSerial,OUT
from usb_voice_host import Phone,serve,Cancelled,WORK,save_json

class VoicePhone(Phone):
    def __init__(self,ram,sid):
        self.ram=ram
        self.sid=sid
    def message(self,operation,turn=0,offset=0,count=0,data=b''):
        # Every queued RPC checks sid/open/mode in the resident. Status polls
        # also check the module tag; the serial lock excludes another uploader.
        if operation==0:
            state=self.ram.state()
            if not state or state['sid']!=self.sid or not state['open'] or state['mode']!=2 or state['tag']!=100:
                raise Cancelled('RAM voice screen ended or module changed')
        request=struct.pack('<4I',operation,turn,offset,count)+data
        if len(request)>64:raise ValueError('RPC request exceeds 64 bytes')
        words=struct.unpack('>32H',request.ljust(64,b'\0'))
        size=self.ram.request(8,self.sid,len(request),*words)
        if size==0 and operation in (2,3):return b''
        reply=self.ram.command(9,self.sid,self.ram.last_sequence)
        if not reply.startswith('+ERAM:D,'):raise ValueError('Missing RAM RPC response')
        raw=bytes.fromhex(reply.split(',')[1])
        if len(raw)!=size:raise ValueError('RAM RPC response length mismatch')
        if operation in (2,3) and raw:
            stage,result=struct.unpack('<2i',raw)
            raise RuntimeError(f'Voice file operation {operation} failed at offset {offset}, stage {stage}, result {result}')
        return raw
    def upload(self,state,data,ms):
        if not 1<=len(data)<=131072 or not 500<=ms<=45000:raise ValueError('Reply exceeds voice slot')
        self.active(state)
        for offset in range(0,len(data),48):
            chunk=data[offset:offset+48]
            self.message(2,state['turn'],offset,len(chunk),chunk)
        self.active(state);crc=zlib.crc32(data)
        self.message(3,state['turn'],len(data),crc,struct.pack('<I',ms))
        return {'bytes':len(data),'crc32':crc,'sha256':hashlib.sha256(data).hexdigest(),'duration_ms':ms}
    def command(self,*args):
        op=args[0]
        if op==3:
            raw=self.message(0)
            if len(raw)!=32:raise ValueError('Invalid voice state size')
            return '+ECODEX:3,'+''.join(f'{v:08x}' for v in struct.unpack('<8I',raw))
        _,sid,turn,offset,*tail=args
        if sid!=self.sid:raise Cancelled('Voice session changed')
        if op==4:
            count=tail[0];raw=self.message(1,turn,offset,count)
            return f'+ECODEX:4,{sid:04x},{turn:04x},{offset:08x},'+raw.hex()
        if op==5:
            count=tail[0];raw=struct.pack('>32H',*tail[1:])[:count]
            for start in range(0,count,48):
                chunk=raw[start:start+48];self.message(2,turn,offset+start,len(chunk),chunk)
            return f'+ECODEX:5,{offset+count:08x}'
        if op==6:
            hi,lo,ms=tail;crc=(hi<<16)|lo
            self.message(3,turn,offset,crc,struct.pack('<I',ms))
            return f'+ECODEX:6,{offset:08x},{crc:08x}'
        raise ValueError('Unsupported voice operation')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',required=True)
    parser.add_argument('--turns',type=int,default=1)
    parser.add_argument('--seconds',type=int,default=600)
    args=parser.parse_args()
    if not 1<=args.turns<=10 or not 30<=args.seconds<=600:parser.error('turns 1..10, seconds 30..600')
    directory=WORK/'ram-sessions'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory.mkdir(parents=True,mode=0o700)
    report={'status':'starting','flash_writes':False,'obex_used':False}
    serial=None;ram=None;sid=None;started=False
    try:
        serial=RamSerial(args.port);serial.transaction_limit=40000
        ram=RamPhone(serial);ram.identify()
        if ram.version!=3:raise ValueError('Resident RPC extension version 3 required')
        state=ram.state()
        if not state or not state['open']:raise ValueError('Open Codex → USB conversation first')
        sid=state['sid'];report['module']=ram.upload(sid,(OUT/'voice.ram').read_bytes())
        ram.request(5,sid);started=True;print('Voice module running. Speak for eight seconds.',flush=True)
        serve(VoicePhone(ram,sid),directory,args.turns,args.seconds)
        # End the bounded trial after the last reply, instead of starting unattended recording.
        deadline=time.monotonic()+50
        while time.monotonic()<deadline:
            state=VoicePhone(ram,sid).state()
            if state['state']!=3:break
            time.sleep(.5)
        ram.stop(sid);started=False;report['status']='completed'
    except Cancelled as exc:report.update(status='cancelled',reason=str(exc));print(str(exc),flush=True)
    except BaseException as exc:report.update(status='failed',error=str(exc));raise
    finally:
        if started:
            try:
                state=ram.state()
                if state and state['sid']==sid and state['open'] and state['tag']==100 and state['mode'] in (2,3):
                    ram.stop(sid)
                    report['module_stopped']=True
            except Exception as exc:
                report['cleanup_error']=str(exc)
                print('Не удалось подтвердить остановку модуля. Нажми «Назад» на телефоне.',flush=True)
        if serial:serial.close()
        report['usb_released']=True;save_json(directory/'session.json',report);print('Session:',directory,flush=True)
if __name__=='__main__':main()
