"""Bounded native RFCOMM worker operations; no audio, SCO or flash."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from build_bt_dte_capsule import OUT
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA
FIELDS=('phase','tag','error','channel','outcome','ignored','busy','cancel',
        'claimed','data_handle','opens','closes','rx_bytes','tx_bytes','data_errors','flow_events','pid','code','crc')
def snapshot(p,sid,command=0):
    s=p.state()
    if not s or s['sid']!=sid or not s['open'] or s['tag']!=117 or s['mode']!=2:
        raise RuntimeError('DTE screen changed; stopping')
    n=p.request(8,sid,1,command<<8,*([0]*31));r=p.command(9,sid,p.last_sequence)
    if n!=76 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad DTE response')
    b=bytes.fromhex(r.split(',')[1])
    if len(b)!=76:raise RuntimeError('Bad DTE length')
    return dict(zip(FIELDS,struct.unpack('<19I',b)))
def wait(p,sid,predicate,report):
    for _ in range(20):
        time.sleep(.25);s=snapshot(p,sid);report.append(s)
        if s['error'] or s['data_errors']:raise RuntimeError('Worker error; retained in RAM')
        if predicate(s):return s
    raise TimeoutError('Worker remains active; no automatic retry')
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
    ap.add_argument('--action',choices=['probe','listen','status','stop'],default='probe');a=ap.parse_args()
    blob=(OUT/'capsule.ram').read_bytes();v=json.loads((OUT/'verification.json').read_text())
    assert v['passed'] and v['launcher_sha256']==sha(blob);validate_package(blob)
    report={'action':a.action,'status':'started','flash_writes':False,'SCO':False,'audio':False,'snapshots':[],'launcher_sha256':sha(blob)}
    path=ROOT/'reports'/('bt-dte-worker-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
    try:
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
        if not s or not s['open']:raise RuntimeError('Open RAM screen required')
        sid=s['sid']
        if a.action in ('probe','listen'):
            if s['mode'] not in (0,1):raise RuntimeError('Idle RAM screen required')
            p.upload(sid,blob);assert p.request(5,sid)==117
            report['ping']=wait(p,sid,lambda x:not x['busy'],report['snapshots'])
            report['start']=snapshot(p,sid,1)
            report['listening']=wait(p,sid,lambda x:x['phase']==2 and x['claimed'],report['snapshots'])
        elif a.action=='status':report['current']=snapshot(p,sid)
        if a.action in ('probe','stop'):
            report['cancel']=snapshot(p,sid,2)
            report['stopped']=wait(p,sid,lambda x:not x['busy'] and not x['claimed'] and not x['data_handle'],report['snapshots'])
            voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
            p.upload(sid,voice);report['voice_restored_without_start']=True
        report['final_state']=p.state();report['status']='completed'
        print(json.dumps({k:report[k] for k in ('listening','current','stopped','final_state') if k in report},indent=2))
    except BaseException as e:report.update(status='failed',error=str(e));raise
    finally:
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
