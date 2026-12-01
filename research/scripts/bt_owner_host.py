"""Bounded resident-worker probe. No audio, SCO, OBEX or flash commands.

ping uploads tag107 and tests only the OSE queue. service requires that ping
has completed and issues exactly one native register/remove request.
"""
import argparse
import json
import struct
import time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT
from se_bt_owner_loader import preflight,OUT

def snapshot(phone,sid,command=0):
    state=phone.state()
    if not state or state['sid']!=sid or not state['open'] or state['mode']!=2 or state['tag']!=107:
        raise RuntimeError('Probe screen or module changed; no further requests')
    size=phone.request(8,sid,1,command<<8,*([0]*31))
    reply=phone.command(9,sid,phone.last_sequence)
    if size!=32 or not reply.startswith('+ERAM:D,'):
        raise ValueError('Invalid worker snapshot')
    raw=bytes.fromhex(reply.split(',')[1])
    if len(raw)!=32:raise ValueError('Wrong worker snapshot length')
    return dict(zip(('phase','tag','error','channel','outcome','ignored','busy','cancel'),struct.unpack('<8I',raw)))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',required=True)
    parser.add_argument('--stage',choices=['ping','service'],required=True)
    args=parser.parse_args()
    preflight()
    report={'stage':args.stage,'flash_writes':False,'audio_started':False,'SCO_started':False,'status':'started'}
    path=ROOT/'reports'/('bt-owner-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    serial=None
    try:
        serial=RamSerial(args.port);phone=RamPhone(serial);phone.identify()
        state=phone.state();report['initial_state']=state
        if not state or not state['open']:raise RuntimeError('Open Codex USB conversation first')
        sid=state['sid']
        if args.stage=='ping':
            if state['mode'] not in (0,1):raise RuntimeError('Expected idle loader; active module left untouched')
            report['module']=phone.upload(sid,(OUT/'probe.ram').read_bytes())
            print('Probe uploaded; starting OSE queue ping.',flush=True)
            if phone.request(5,sid)!=107:raise RuntimeError('Wrong running module tag')
        else:
            before=snapshot(phone,sid);report['before']=before
            if before['phase'] or before['error'] or before['busy'] or before['outcome']!=2:
                raise RuntimeError('Successful queue ping required; no native request sent')
            report['request_submitted']=True
            report['first']=snapshot(phone,sid,1)
            print('One native service probe submitted.',flush=True)
        expected=2 if args.stage=='ping' else 1
        deadline=time.monotonic()+10;report['snapshots']=[]
        for _ in range(12):
            if time.monotonic()>=deadline:break
            time.sleep(.5)
            result=snapshot(phone,sid);report['snapshots'].append(result)
            print('Worker:',result,flush=True)
            if result['error'] or result['phase']==4:raise RuntimeError('Native probe error; no retry')
            if result['phase']==0 and result['busy']==0 and result['outcome']==expected:
                report['status']='completed';break
        else:pass
        if report['status']!='completed':raise TimeoutError('Worker did not finish; no retry or unload')
        report['final_state']=phone.state()
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        if serial:serial.close()
        report['usb_released']=True
        path.write_text(json.dumps(report,indent=2)+'\n')
        print('Report:',path,flush=True)

if __name__=='__main__':main()
