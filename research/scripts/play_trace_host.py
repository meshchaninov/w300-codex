"""Run bounded playback-only trace, then restore working voice without starting it."""
import argparse,hashlib,json,struct,time
from datetime import datetime,timezone
from pathlib import Path
from ram_loader_host import ROOT,RamPhone,RamSerial
from audio_trace_host import rpc
from build_play_trace import OUT

def read_status(ram,sid):
    raw=rpc(ram,sid,struct.pack('<3I',0,0,0))
    if len(raw)!=12:raise ValueError('Invalid play trace status')
    return struct.unpack('<3I',raw)

def read_row(ram,sid,index):
    data=b''
    for offset in (0,128,256):
        raw=rpc(ram,sid,struct.pack('<3I',4,index,offset))
        if len(raw)!=min(128,304-offset):raise ValueError('Incomplete trace row')
        data+=raw
    i,ms,handle,done=struct.unpack_from('<4I',data)
    if i!=index:raise ValueError('Wrong trace index')
    return {'index':i,'scheduled_ms':ms,'play_handle':handle,'done':done,
            'mixer_state_hex':data[16:48].hex(),'DSP_configuration_hex':data[48:92].hex(),
            'AUC_frequency':data[92],'AUC_open_paths':data[93],
            'BT_route_enabled':data[94],'audio_manager_flag':data[95],
            'AUC_slots_hex':data[96:296].hex(),'session_gain_result':struct.unpack_from('<i',data,296)[0],
            'session_gain_db':struct.unpack_from('<b',data,300)[0],'session_gain_class':data[301]}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',required=True)
    args=parser.parse_args()
    tests=json.loads((OUT/'verification.json').read_text())
    binary=(OUT/'trace.ram').read_bytes()
    if not tests['passed'] or hashlib.sha256(binary).hexdigest()!=tests['sha256']:raise ValueError('Trace unverified')
    for name,digest in tests['source_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('Changed source '+name)
    voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
    if hashlib.sha256(voice).hexdigest()!='cadc1e759eebc828d53d79f1c0c78e515f8de6cd01321489d1c73cfe1637d797':raise ValueError('Working voice changed')
    report={'status':'starting','microphone_used':False,'SCO_enabled':False,'flash_writes':False}
    path=ROOT/'reports'/('play-trace-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    serial=None;ram=None;sid=None;loaded=False
    try:
        serial=RamSerial(args.port);ram=RamPhone(serial);ram.identify();s=ram.state()
        if not s or not s['open'] or s['mode']!=1 or s['tag'] not in (0,100,110):
            raise RuntimeError('Open idle Codex RAM screen first')
        sid=s['sid'];ram.upload(sid,binary);loaded=True;ram.request(5,sid)
        print('Playing the cached Cove phrase; microphone stays off.',flush=True)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            s=ram.state()
            if not s or not s['open'] or s['sid']!=sid or s['tag']!=110 or s['mode']!=2:
                raise RuntimeError('Trace screen closed or module changed')
            done,count,ms=read_status(ram,sid)
            if done==1 and count==8:break
            if done:raise RuntimeError('Trace stopped early')
            time.sleep(.5)
        else:raise TimeoutError('Play trace deadline')
        report['rows']={str(i):read_row(ram,sid,i) for i in range(count)}
        ram.stop(sid);ram.upload(sid,voice);loaded=False
        report.update(status='completed',voice_restored=True,final_state=ram.state())
        print('Eight snapshots saved. Voice v2 restored; microphone not started.',flush=True)
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        if loaded and ram:
            try:
                s=ram.state()
                if s and s['sid']==sid and s['open'] and s['tag']==110:
                    ram.stop(sid);ram.upload(sid,voice);report['voice_restored']=True
            except Exception as exc:report['cleanup_error']=str(exc)
        if serial:serial.close()
        report['usb_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
