"""One bounded live RAM-capsule verification; no flash, audio or SCO.

Checks ping, native register/remove, then detaches/reloads the launcher and
requires the same OSE PID and copied code pointer. Restores working voice
without starting it only after native ownership is proven released.
"""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from build_bt_capsule import OUT
from build_ram_loader import sha
VOICE_SHA='cadc1e759eebc828d53d79f1c0c78e515f8de6cd01321489d1c73cfe1637d797'
def snapshot(p,sid,command=0):
    s=p.state()
    if not s or s['sid']!=sid or not s['open'] or s['tag']!=113 or s['mode']!=2:
        raise RuntimeError('RAM capsule screen changed; no further commands')
    n=p.request(8,sid,1,command<<8,*([0]*31))
    r=p.command(9,sid,p.last_sequence)
    if n!=44 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad capsule reply')
    b=bytes.fromhex(r.split(',')[1])
    if len(b)!=44:raise RuntimeError('Bad capsule reply length')
    return dict(zip(('phase','tag','error','channel','outcome','ignored','busy','cancel','pid','code','crc'),struct.unpack('<11I',b)))
def wait(p,sid,outcome,report):
    for _ in range(20):
        time.sleep(.25);s=snapshot(p,sid);report.append(s)
        if s['error'] or s['phase']==4:raise RuntimeError('Native worker error; no automatic retry')
        if not s['busy'] and not s['phase'] and s['outcome']==outcome:return s
    raise TimeoutError('Worker still owns pending operation; leaving code pinned')
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
    blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
    verify=json.loads((OUT/'verification.json').read_text())
    assert verify['passed'] and verify['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
    validate_package(blob);validate_package(voice)
    report={'flash_writes':False,'SCO':False,'audio':False,'status':'started','snapshots':[],'launcher_sha256':sha(blob)}
    path=ROOT/'reports'/('bt-capsule-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
    try:
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
        if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
        sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==113
        first=wait(p,sid,2,report['snapshots']);report['ping']=first
        print('Copied RAM worker ping completed.',flush=True)
        report['service_start']=snapshot(p,sid,1)
        report['service_end']=wait(p,sid,1,report['snapshots'])
        print('Native register/remove completed.',flush=True)
        p.upload(sid,voice);report['detached_state']=p.state()
        p.upload(sid,blob);assert p.request(5,sid)==113
        last=wait(p,sid,2,report['snapshots']);report['reattached']=last
        assert (last['pid'],last['code'],last['crc'])==(first['pid'],first['code'],first['crc'])
        print('Same RAM worker reused after module replacement.',flush=True)
        p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True
        report['status']='completed'
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n')
        print('Report:',path,flush=True)
if __name__=='__main__':main()
