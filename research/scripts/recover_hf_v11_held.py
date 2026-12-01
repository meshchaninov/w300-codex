"""One explicit v11 service-removal retry after both transports have closed."""
import argparse, json, time
from datetime import datetime, timezone
from bt_hf_capsule_host import snapshot
from ram_loader_host import RamPhone, RamSerial, ROOT, validate_package
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
    out=ROOT/'build/bt-hf-capsule-v11'
    before=json.loads((out/'plan-before-recovery.json').read_text())
    after=json.loads((out/'plan.json').read_text())
    v=json.loads((out/'verification.json').read_text());blob=(out/'capsule.ram').read_bytes()
    assert before['worker_sha256']==after['worker_sha256']
    assert before['worker']==after['worker']
    assert v['passed'] and v['launcher_sha256']==sha(blob)==after['launcher_sha256']
    validate_package(blob)
    report={'flash_writes':False,'action':'single held-service retry','snapshots':[],'status':'started'}
    path=ROOT/'reports'/('bt-hf-v11-recovery-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    serial=None
    try:
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();state=p.state();report['initial_state']=state
        assert state and state['open'] and state['mode']==2 and state['tag']==131
        sid=state['sid'];old=snapshot(p,sid);report['before']=old
        assert old['phase']==5 and old['error']==3 and old['busy'] and old['cancel']
        assert not old['data_handle'] and not old['peer_connection'] and old['hf_phase']==0
        assert old['sco_phase'] in (0,5) and old['sco_handle']==65535
        p.upload(sid,blob);assert p.request(5,sid)==131
        attached=snapshot(p,sid);report['attached']=attached
        assert all(attached[k]==old[k] for k in ('pid','code','crc','phase','cancel'))
        report['request']=snapshot(p,sid,11)
        for _ in range(32):
            time.sleep(.25);s=snapshot(p,sid);report['snapshots'].append(s)
            if not s['busy'] and not s['claimed'] and not s['data_handle'] and not s['error']:
                report['stopped']=s;break
        else:raise RuntimeError('Explicit retry did not release service; worker retained, no further retry')
        voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
        p.upload(sid,voice);report['voice_restored_without_start']=True
        report['final_state']=p.state();report['status']='completed'
        print(json.dumps({'status':report['status'],'final_state':report['final_state']},indent=2))
    except BaseException as e:report.update(status='failed',error=str(e));raise
    finally:
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)

if __name__=='__main__':main()
