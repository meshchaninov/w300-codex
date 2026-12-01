"""Bounded native route application through the verified HFP RAM bridge."""
import struct
import time
from route_capsule_host import FIELDS, PCM_FIELDS
TAG=194

def refused_without_mutation(current,before):
    """Error 1 is preflight admission failure; require independent counters."""
    return (current.get('error')==1 and before is not None and
        all(current.get(k)==0 for k in ('phase','native_status','busy','held','touched')) and
        all(k in before and k in current and current[k]==before[k] for k in
            ('pid','code','crc','generation','apply_sends','restore_sends')))

def snapshot(p,sid,command=60,expected_tag=TAG):
    s=p.state()
    if not s or s['sid']!=sid or not s['open'] or s['mode']!=2 or s['tag']!=expected_tag:
        raise RuntimeError('Route bridge session changed')
    n=p.request(8,sid,1,command<<8,*([0]*31));r=p.command(9,sid,p.last_sequence)
    fields=PCM_FIELDS if expected_tag in (207,208,210,212,215,217,218,222) else FIELDS
    if n!=(len(fields)+3)*4 or not r.startswith('+ERAM:D,'):raise RuntimeError('Invalid route bridge reply')
    v=struct.unpack('<'+str(len(fields)+3)+'I',bytes.fromhex(r.split(',')[1]))
    out=dict(zip(fields,v));out.update(pid=v[-3],code=v[-2],crc=v[-1]);return out

def wait(p,sid,phase,log,sleep=time.sleep,expected_tag=TAG):
    for _ in range(40):
        s=snapshot(p,sid,expected_tag=expected_tag);log.append(s)
        if phase!=0 and s['error'] and not s['busy'] and s['phase']==0:
            raise RuntimeError('Route worker refused request: error '+str(s['error']))
        if s['phase']==5:raise RuntimeError('Route restore pinned; no repeat or forced replacement')
        if s['phase']==phase and (phase or not s['busy']):return s
        sleep(.2)
    raise TimeoutError('Route request pending; do not resend')

def preflight(p,sid,report,expected_tag=TAG):
    report['route_snapshots']=[]
    initial=snapshot(p,sid,expected_tag=expected_tag);report['route_initial_published']=initial
    if initial['busy'] or initial['held']:
        raise RuntimeError('Route worker already owns an operation')
    # Idle snapshots are intentionally event-driven. Refresh in the owning
    # process before treating cached AUC paths/codec state as current.
    report['route_refresh_request']=snapshot(p,sid,63,expected_tag=expected_tag)
    before=wait(p,sid,0,report['route_snapshots'],expected_tag=expected_tag);report['route_before']=before
    if before['busy'] or before['held'] or before['guard'] or before['AUC_paths']!=1 or before['current_kind'] not in ((1,2,3) if expected_tag in (207,208,210,212,215,217,218,222) else (1,2)):
        raise RuntimeError('Route worker or native audio not ready')
    return before

def apply(p,sid,report,expected_tag=TAG):
    preflight(p,sid,report,expected_tag=expected_tag)
    report['route_apply_attempted']=True
    report['route_apply_request']=snapshot(p,sid,61,expected_tag=expected_tag)
    active=wait(p,sid,2,report['route_snapshots'],expected_tag=expected_tag);report['route_active']=active
    if active['error'] or active['guard'] or active['native_status'] or active['desired_earpiece']!=0x204:
        raise RuntimeError('Native route not confirmed')
    c5=active['codec_c5_c9_cc']&255;cc=active['codec_c5_c9_cc']>>16&255
    if c5&0xf8!=0x90 or cc&15!=6:
        raise RuntimeError('Active native output did not apply earpiece selectors')
    if expected_tag in (207,208,210,212,215,217,218,222) and (active['codec_c5_c9_cc']&0x400 or active['expected_PCMO_TRISTATE']):
        raise RuntimeError('Native PCM output enable not confirmed')

def release_pcm_line(p,sid,report,expected_tag=207,sleep=time.sleep):
    """Return PCMO choice while AUC remains open; remaining fields wait for close."""
    if expected_tag not in (207,208,210,212,215,217,218,222):raise ValueError('Staged teardown requires route2')
    report['route_pcm_release_request']=snapshot(p,sid,62,expected_tag=expected_tag)
    for _ in range(40):
        s=snapshot(p,sid,expected_tag=expected_tag);report['route_snapshots'].append(s)
        if s['phase']==5:raise RuntimeError('PCM restoration pinned; retain AUC and launcher')
        if (s['phase']==0 and not s['busy'] and not s['held']) or (s['phase']==4 and s['touched']<=4):
            if (s['codec_c5_c9_cc']>>10&1)!=s['backup_PCMO_TRISTATE'] or s['expected_PCMO_TRISTATE']!=s['backup_PCMO_TRISTATE']:
                raise RuntimeError('PCM output baseline not restored before AUC close')
            report['route_pcm_released']=s;return s
        sleep(.2)
    raise TimeoutError('PCM release pending; do not close AUC or resend')

def restore(p,sid,report,expected_tag=TAG):
    current=snapshot(p,sid,expected_tag=expected_tag);report['route_cleanup_initial']=current
    if current['busy']:
        report['route_restore_request']=snapshot(p,sid,62,expected_tag=expected_tag)
        current=wait(p,sid,0,report['route_snapshots'],expected_tag=expected_tag)
    report['route_restored']=current
    before=report['route_before']
    refused=refused_without_mutation(current,before)
    if (current['error'] and not refused) or current['held'] or current['phase'] or current['busy']:
        raise RuntimeError('Native route cleanup failed')
    if refused:report['route_refused_without_mutation']=True
    # Output is now closed, so compare desired selectors and input gain fields,
    # not the applied output cache, which native AUC close intentionally clears.
    if (current['desired_earpiece']!=before['desired_earpiece'] or
        current['codec_c5_c9_cc']&255!=before['codec_c5_c9_cc']&255 or
        current['current_kind']!=before['current_kind']):
        raise RuntimeError('Native route backup restoration mismatch')
    if expected_tag in (207,208,210,212,215,217,218,222) and (current['codec_c5_c9_cc']&0x400)!=(before['codec_c5_c9_cc']&0x400):
        raise RuntimeError('PCM output backup restoration mismatch')
