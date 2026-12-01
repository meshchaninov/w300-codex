"""One active-window cancel; never closes AUC independently of the coordinator."""
import struct,time
from functools import partial
from bt_hf_capsule_host import snapshot as hf_snapshot
from auc_dispatch_capsule_host import snapshot as dsp_snapshot
from bt_hf_route_fields_snapshot import snapshot as route_snapshot
from bt_hf_dsp_pcm_codec_window_snapshot import MonitorFailure
TAG=215
PROGRESS=('busy','callback_active','stage','dirty','writes','port_sends','cancel','used')
def fixed(p,sid,command,names,expected_tag=TAG):
    s=p.state()
    if not s or s['sid']!=sid or not s['open'] or s['mode']!=2 or s['tag']!=expected_tag:
        raise MonitorFailure('Cancellation screen changed; do not retry')
    n=p.request(8,sid,1,command<<8,*([0]*31));raw=p.command(9,sid,p.last_sequence)
    if n!=len(names)*4 or not raw.startswith('+ERAM:D,'):raise MonitorFailure('Invalid fixed progress reply')
    return dict(zip(names,struct.unpack('<'+'I'*len(names),bytes.fromhex(raw.split(',')[1]))))
def validate_final(s):
    v=s['samples']
    return (not s['busy'] and not s['active'] and not s['error'] and not s['hook_error'] and
        s['outcome']==3 and s['cancel']==1 and s['sampled']==1 and s['auc_calls']==1 and
        s['callback_pid']==s['auc_pid'] and s['callback_pointer']==0x448fc949 and
        v[:5]==[0,12,0x68b5b0d8,3,0x10001] and (v[5]&65535)==v[5]>>16 and
        1203<=v[6]<=8192 and v[7]==(12<<16)|149 and s['codec_capture_seen'] and
        s['slot_config7']==0x3000 and s['slot_config8']==0x1010)
def run(p,sid,log,sleep=time.sleep):
    dsp=partial(dsp_snapshot,expected_tag=TAG);hf=partial(hf_snapshot,expected_tag=TAG)
    before=dsp(p,sid,19);log.append({'before':before})
    if before['busy'] or before['active'] or before['samples'][7]:raise MonitorFailure('p18 unavailable/already used')
    seen=False;started=time.monotonic()
    try:
        log.append({"start":dsp(p,sid,18)})
        for _ in range(30):
            state=fixed(p,sid,65,PROGRESS);log.append({'progress':state})
            if state['busy'] and state['stage']==6 and state['dirty'] and state['writes']==74 and state['port_sends']==4:
                seen=True;break
            if not state['busy']:raise MonitorFailure('Audio ended before active cancellation was observed')
            sleep(.05)
        if not seen:raise MonitorFailure('No active DSP window; retain module until state is reconciled')
        # Cancel immediately after the software stage confirms native resume.
        cancel_at=time.monotonic();log.append({'stop_request':hf(p,sid,2)})
        for _ in range(100):
            cleanup=fixed(p,sid,64,('phase','error','ticks'));log.append({'cleanup':cleanup})
            if cleanup['error'] or cleanup['phase']==6:raise MonitorFailure('Ordered cleanup pinned: '+str(cleanup))
            if cleanup['phase']==5:break
            sleep(.1)
        else:raise MonitorFailure('Ordered cleanup pending; no separate audio close')
        final=dsp(p,sid,19);log.append({'final_DSP':final})
        if not validate_final(final):raise MonitorFailure('Cancelled DSP restoration not verified: '+str(final['samples']))
        route=route_snapshot(p,sid,expected_tag=TAG);closed=hf(p,sid)
        if any(route[k] for k in ('phase','error','native_status','busy','held','touched')):raise MonitorFailure('Route restoration incomplete')
        if any(closed[k] for k in ('busy','claimed','data_handle','peer_connection','error','data_errors')):raise MonitorFailure('HF close incomplete')
        audio=hf(p,sid,16);audio_values=list(audio.values())[21:29]
        if audio_values[0] or audio_values[1] or audio_values[4] or audio_values[5]:raise MonitorFailure('AUC handle still held')
        return dict(ordered_stop_verified=True,active_cancel_observed=True,
            cancel_to_cleanup_seconds=time.monotonic()-cancel_at,total_seconds=time.monotonic()-started,
            original_code_restored=True,physical_slot_config_restored=True,
            final_DSP=final,route_restored=route,HF_closed=closed,local_audio_final=audio_values,
            duplex_audio_verified=False)
    except MonitorFailure:raise
    except Exception as exc:raise MonitorFailure('Active cancel transport uncertain: '+str(exc)) from exc
