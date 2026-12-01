"""Register/close a Bluetooth service using ordered stop. No audio commands.

Requires open, idle RAM screen. Never invokes the consumed DSP p17 probe.
Exercises both module-command cancellation and resident STOP without closing
GUI, then restores the voice module without running it.
"""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from bt_hf_capsule_host import snapshot
from bt_capsule_host import VOICE_SHA
from build_bt_hf_ordered_stop import OUT
from build_ram_loader import sha
TAG=213
class Phone(RamPhone):
    def request(self,op,sid,*args):
        if op==8:
            if len(args)!=33 or args[0]!=1 or args[1] not in tuple(x<<8 for x in (0,1,2,13,64)) or any(args[2:]):
                raise ValueError('Only service and ordered-stop commands allowed; no DSP/audio')
        return super().request(op,sid,*args)
def diagnostic(p,sid):
    n=p.request(8,sid,1,64<<8,*([0]*31));raw=p.command(9,sid,p.last_sequence)
    if n!=12 or not raw.startswith('+ERAM:D,'):raise RuntimeError('Invalid cleanup snapshot')
    return dict(zip(('phase','error','ticks'),struct.unpack('<3I',bytes.fromhex(raw.split(',')[1]))))
def stop_resident(p,sid,log):
    p.request(6,sid);end=time.monotonic()+30
    while time.monotonic()<end:
        s=p.state();log.append(s)
        if not s or s['sid']!=sid or not s['open']:raise RuntimeError('RAM screen changed')
        if s['mode']==1:return s
        if s['mode']!=3:raise RuntimeError('Unexpected RAM state during cleanup')
        time.sleep(.2)
    raise TimeoutError('Ordered stop pending; retained module, do not replace')
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
    blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
    v=json.loads((OUT/'verification.json').read_text());l=json.loads((ROOT/'build/loader-deferred-stop-test/verification.json').read_text())
    assert v['passed'] and l['passed'] and v['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
    assert validate_package(blob)['tag']==TAG;validate_package(voice)
    report=dict(status='started',flash_writes=False,DSP_operations=False,audio_opened=False,cycles=[],launcher_sha256=sha(blob))
    path=ROOT/'reports'/('ordered-stop-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
    try:
        serial=RamSerial(a.port);p=Phone(serial);p.identify();s=p.state();report['initial_state']=s
        if not s or not s['open'] or s['mode']!=1:raise RuntimeError('Idle open RAM screen required')
        sid=s['sid'];p.upload(sid,blob)
        for mode in ('module_command','resident_STOP'):
            assert p.request(5,sid)==TAG
            row=dict(mode=mode,statuses=[],cleanup=[]);report['cycles'].append(row)
            row['before']=snapshot(p,sid,expected_tag=TAG)
            if row['before']['busy'] or row['before']['claimed']:raise RuntimeError('Existing Bluetooth worker not idle')
            row['listen_request']=snapshot(p,sid,1,expected_tag=TAG)
            end=time.monotonic()+10
            while time.monotonic()<end:
                state=snapshot(p,sid,expected_tag=TAG);row['statuses'].append(state)
                if state['error']:raise RuntimeError('Service registration failed')
                if state['phase']==3:break
                time.sleep(.2)
            else:raise TimeoutError('Registration pending; no duplicate request')
            if mode=='module_command':
                row['stop_request']=snapshot(p,sid,2,expected_tag=TAG);end=time.monotonic()+30
                while time.monotonic()<end:
                    d=diagnostic(p,sid);row['cleanup'].append(d)
                    if d['error'] or d['phase']==6:raise RuntimeError('Ordered cleanup pinned: '+str(d))
                    if d['phase']==5:break
                    time.sleep(.2)
                else:raise TimeoutError('Cleanup pending; module retained')
                row['closed']=snapshot(p,sid,expected_tag=TAG)
                assert not any(row['closed'][k] for k in ('busy','claimed','data_handle','peer_connection','error','data_errors'))
            row['resident_states']=[];stop_resident(p,sid,row['resident_states'])
        # START is attachment/status only; observe the worker after native STOP.
        assert p.request(5,sid)==TAG
        report['final_worker']=snapshot(p,sid,expected_tag=TAG)
        assert not any(report['final_worker'][k] for k in ('busy','claimed','data_handle','peer_connection','error','data_errors'))
        report['final_stop_states']=[];stop_resident(p,sid,report['final_stop_states'])
        p.upload(sid,voice);report['final_state']=p.state();report['status']='completed'
        print(json.dumps({k:report[k] for k in ('status','final_worker','final_state')},indent=2))
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print(path,flush=True)
if __name__=='__main__':main()
