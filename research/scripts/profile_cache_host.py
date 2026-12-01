"""Read the two fixed APF cache entries twice while audio is idle, restore voice.

No profile is loaded and no hardware audio settings are changed. Cache equality
is not physical codec readback. Never retries an ambiguous handset operation.
"""
import argparse,hashlib,json,struct
from datetime import datetime,timezone
from codec_trace_host import rpc
from ram_loader_host import RamPhone,RamSerial,ROOT
from build_profile_cache import OUT
from bt_capsule_host import VOICE_SHA


def read(p,sid,names_only=False):
    def get(slot,page):
        s=p.state()
        if not s or s['sid']!=sid or not s['open'] or s['mode']!=2 or s['tag']!=188:
            raise RuntimeError('Profile cache screen changed')
        b=rpc(p,sid,struct.pack('<II',slot,page));expected=32 if slot==2 else 110 if page==35 else 128
        if len(b)!=expected:raise RuntimeError('Short profile cache response')
        return b
    passes=[]
    for turn in range(2):
        before=get(2,0)
        if before[9]>=2:raise RuntimeError('Current profile slot out of bounds')
        slots=[b''.join(get(slot,page) for page in range(4 if names_only else 36)) for slot in range(2)]
        after=get(2,0)
        if before!=after:raise RuntimeError('Profile selector changed during read')
        passes.append((before,slots))
        print('Profile cache read',turn+1,'of 2 complete',flush=True)
    stable=passes[0]==passes[1];meta,slots=passes[1]
    rows=[]
    for i,b in enumerate(slots):
        text=b[:512].decode('utf-16le')
        if '\0' not in text:raise RuntimeError('Profile path has no terminator')
        name=text.split('\0',1)[0]
        rows.append(dict(slot=i,name=name,current=i==meta[9],bytes=len(b),sha256=hashlib.sha256(b).hexdigest(),cache_hex=b.hex()))
    return dict(stable_two_reads=stable,names_only=names_only,profile_state_hex=meta.hex(),current_slot=meta[9],slots=rows,physical_register_readback=False)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
    ap.add_argument('--names-only',action='store_true',help='Read only the two fixed 512-byte profile names twice')
    a=ap.parse_args()
    v=json.loads((OUT/'verification.json').read_text());blob=(OUT/'module.ram').read_bytes()
    assert v['passed'] and hashlib.sha256(blob).hexdigest()==v['sha256']
    for n,d in v['source_sha256'].items():assert hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==d,n
    voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert hashlib.sha256(voice).hexdigest()==VOICE_SHA
    path=ROOT/'reports'/('profile-cache-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    report=dict(status='started',flash_writes=False,codec_writes=False,launcher_sha256=v['sha256'])
    serial=None;p=None;sid=None;started=False
    try:
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state()
        if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle RAM screen required')
        sid=s['sid'];p.upload(sid,blob);p.request(5,sid);started=True
        report['cache']=read(p,sid,a.names_only)
        if not report['cache']['stable_two_reads']:raise RuntimeError('APF cache changed; no profile will be applied')
        p.stop(sid);started=False;p.upload(sid,voice)
        report.update(status='completed',voice_restored=True,final_state=p.state())
        print(json.dumps([{k:v for k,v in row.items() if k!='cache_hex'} for row in report['cache']['slots']],ensure_ascii=False),flush=True)
    except BaseException as e:report.update(status='failed',error=str(e));raise
    finally:
        if started and p:
            try:
                s=p.state()
                if s and s['sid']==sid and s['open'] and s['tag']==188:
                    p.stop(sid);p.upload(sid,voice);report['voice_restored']=True
            except Exception as e:report['cleanup_error']=str(e)
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
