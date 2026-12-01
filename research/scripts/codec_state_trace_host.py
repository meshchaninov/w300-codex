"""One known voice cycle, read-only audio-state trace, then restore voice v2.

Loads tag186 into the idle RAM screen; speech is not needed for cache comparison.
No Bluetooth/SCO calls or flash writes. Plays an existing verified Cove sample.
"""
import argparse,json,struct,time,hashlib
from datetime import datetime,timezone
from pathlib import Path
from ram_loader_host import RamPhone,RamSerial,ROOT
from ram_voice_host import VoicePhone
from build_codec_state_trace import OUT

def rpc(ram,sid,data):
    if not 1<=len(data)<=64:raise ValueError('RPC size')
    words=struct.unpack('>32H',data.ljust(64,b'\0'))
    count=ram.request(8,sid,len(data),*words)
    if count==0:return b''
    response=ram.command(9,sid,ram.last_sequence)
    if not response.startswith('+ERAM:D,'):raise ValueError('Missing data')
    raw=bytes.fromhex(response.split(',')[1])
    if len(raw)!=count:raise ValueError('Wrong RPC reply size')
    return raw

class TracePhone(VoicePhone):
    def message(self,operation,turn=0,offset=0,count=0,data=b''):
        if operation==0:
            s=self.ram.state()
            if not s or s['sid']!=self.sid or not s['open'] or s['mode']!=2 or s['tag']!=186:
                raise RuntimeError('Trace screen ended or module changed')
            return rpc(self.ram,self.sid,struct.pack('<4I',0,0,0,0))
        return super().message(operation,turn,offset,count,data)
    def codec(self,index):
        chunks=[rpc(self.ram,self.sid,struct.pack('<III',5,index,page)) for page in range(6)]
        if any(len(chunk)!=128 for chunk in chunks):raise ValueError('Incomplete codec snapshot')
        return b''.join(chunks)
    def control(self,index):
        raw=rpc(self.ram,self.sid,struct.pack("<III",5,index,6))
        if len(raw)!=96:raise ValueError("Incomplete codec state snapshot")
        return dict(software_state_hex=raw[:64].hex(),profile_state_hex=raw[64:].hex(),physical_readback=False)
    def trace(self,index):
        raw=rpc(self.ram,self.sid,struct.pack('<II',4,index))
        if not raw:return None
        if len(raw)!=96 or struct.unpack_from('<I',raw)[0]!=index:raise ValueError('Invalid trace row')
        phase,event,turn,seen=struct.unpack_from('<4I',raw)
        return {'phase':phase,'event':event,'turn':turn,'seen':seen,
            'mixer_state_hex':raw[16:48].hex(),'DSP_configuration_hex':raw[48:92].hex(),
            'AUC_frequency':raw[92],'AUC_open_paths':raw[93],
            'BT_route_enabled':raw[94],'audio_manager_flag':raw[95]}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',required=True)
    args=parser.parse_args()
    meta=json.loads((OUT/'plan.json').read_text());tests=json.loads((OUT/'verification.json').read_text())
    if not tests['passed'] or tests['sha256']!=meta['sha256']:raise ValueError('Trace verification missing')
    for name,digest in tests['source_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Verified source changed: '+name)
    if hashlib.sha256((OUT/'trace.ram').read_bytes()).hexdigest()!=meta['sha256']:raise ValueError('Trace binary changed')
    reply=ROOT/'build/voice/cove-repeat/codex-reply-01.mp3'
    clip=json.loads((ROOT/'build/audio-trace-candidate/clip.json').read_text());audio=reply.read_bytes()
    if hashlib.sha256(audio).hexdigest()!=clip['sha256']:raise ValueError('Cove clip changed')
    path=ROOT/'reports'/('codec-state-trace-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    report={'status':'starting','flash_writes':False,'SCO_enabled':False,'trace_module_sha256':meta['sha256']}
    serial=None;ram=None;sid=None;started=False
    try:
        serial=RamSerial(args.port);ram=RamPhone(serial);ram.identify();state=ram.state()
        if not state or not state['open'] or state['mode'] not in (0,1):
            raise RuntimeError('Idle open RAM screen required')
        sid=state['sid'];ram.upload(sid,(OUT/'trace.ram').read_bytes());phone=TracePhone(ram,sid)
        ram.request(5,sid);started=True
        print('Capturing codec cache during eight-second native recording.',flush=True)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            state=phone.state()
            if state['state']==2:break
            if state['state'] not in (1,):raise RuntimeError('Voice capture failed')
            time.sleep(.5)
        else:raise TimeoutError('Recording did not settle')
        report['recording_bytes']=state['size']
        report['recording_trace']=phone.trace(2)
        report['codec_idle_hex']=phone.codec(0).hex()
        report['codec_recording_hex']=phone.codec(1).hex()
        report['control_idle']=phone.control(0)
        report['control_recording']=phone.control(1)
        print('Recording complete. Sending the known Cove sample.',flush=True)
        phone.upload(state,audio,clip['ms'])
        deadline=time.monotonic()+clip['ms']/1000+20
        report['rows']={}
        while time.monotonic()<deadline:
            state=phone.state()
            if state['state']==3:report['rows']['4']=phone.trace(4)
            if state['state']==0:break
            if state['state'] not in (2,3):raise RuntimeError('Unexpected playback state')
            time.sleep(.5)
        else:raise TimeoutError('Playback did not complete')
        for i in range(10):
            row=phone.trace(i)
            if row:report['rows'][str(i)]=row
        report['codec_playback_hex']=phone.codec(2).hex()
        report['control_playback']=phone.control(2)
        ram.stop(sid);started=False
        voice=ROOT/'build/ram-loader/voice.ram'
        if hashlib.sha256(voice.read_bytes()).hexdigest()!='cadc1e759eebc828d53d79f1c0c78e515f8de6cd01321489d1c73cfe1637d797':raise ValueError('Working voice drift')
        ram.upload(sid,voice.read_bytes());report.update(status='completed',voice_restored=True)
        print('Trace saved; voice v2 restored without starting microphone.',flush=True)
    except BaseException as exc:report.update(status='failed',error=str(exc));raise
    finally:
        if started and ram:
            try:
                s=ram.state()
                if s and s['sid']==sid and s['open'] and s['tag']==186:ram.stop(sid)
            except Exception as exc:report['cleanup_error']=str(exc)
        if serial:serial.close()
        report['usb_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
