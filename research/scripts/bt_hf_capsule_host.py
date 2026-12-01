"""Native HFP worker and scoped SCO operations; no PCM/audio or flash."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package,ResidentError
from build_bt_hf_capsule import OUT
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA
FIELDS=('phase','tag','error','channel','outcome','ignored','busy','cancel',
        'claimed','data_handle','opens','closes','rx_bytes','tx_bytes','data_errors','flow_events','hf_phase','hf_error','ag_features','attributes_done','ready_count','sco_phase','sco_status','sco_handle','peer_connection','peer_address_low','peer_address_high','peer_opens','peer_closes','pid','code','crc')
def snapshot(p,sid,command=0,expected_tag=135):
    # A seqlock snapshot may reject an overlapping writer. Only retry completed
    # failures of pure status reads, never an action or an uncertain timeout.
    for attempt in range(3):
        s=p.state()
        if not s or s['sid']!=sid or not s['open'] or s['tag']!=expected_tag or s['mode']!=2:
            raise RuntimeError('HF screen changed; stopping')
        try:
            n=p.request(8,sid,1,command<<8,*([0]*31));break
        except ResidentError as exc:
            if exc.code!=6 or exc.operation!=8 or command not in (0,5,7,10,16,17) or attempt==2:raise
            p.hf_status_retries=getattr(p,'hf_status_retries',0)+1;time.sleep(.05)
    r=p.command(9,sid,p.last_sequence)
    if n!=128 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad HF response')
    b=bytes.fromhex(r.split(',')[1])
    if len(b)!=128:raise RuntimeError('Bad HF length')
    return dict(zip(FIELDS,struct.unpack('<32I',b)))
def wait(p,sid,predicate,report,expected_tag=135):
    for _ in range(20):
        time.sleep(.25);s=snapshot(p,sid,expected_tag=expected_tag);report.append(s)
        if predicate(s) and not s['busy'] and not s['claimed'] and not s['data_handle']:return s
        if s['error'] or s['data_errors']:raise RuntimeError('Worker error; retained in RAM')
        if predicate(s):return s
    raise TimeoutError('Worker remains active; no automatic retry')
def main():
    from functools import partial
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
    ap.add_argument('--pcm-read',action='store_true',help='Use tag146 launcher and existing fixed-address PCM reader')
    ap.add_argument('--dsp-read',action='store_true',help='Use tag158 launcher and existing DSP6 read worker')
    ap.add_argument('--action',choices=['probe','listen','relisten','status','stop','sco-start','sco-stop','incoming-status','policy-status','incoming-enable','incoming-disable','gate-status'],default='probe')
    ap.add_argument('--dsp-block',action='store_true',help='Use tag161 launcher with existing fixed-region DSP block reader')
    ap.add_argument('--dsp-same-value',action='store_true',help='Use tag163 launcher; does not itself trigger the DSP write')
    ap.add_argument('--dsp-pause',action='store_true',help='Use tag165 launcher; no source stop/resume is triggered here')
    ap.add_argument('--dsp-quiesce',action='store_true',help='Use tag167 for one source/sink pause and restore; no DSP code write')
    ap.add_argument('--dsp-name-marker',action='store_true',help='Tag169: paused diagnostic-name changed-value write and exact restore')
    ap.add_argument('--dsp-pcm-monitor',action='store_true',help='Tag171: temporary mono IRQ code monitor and verified rollback')
    ap.add_argument('--dsp-pcm-slot',action='store_true',help='Tag173: temporary second PCM slot configuration with rollback')
    ap.add_argument('--dsp-pcm-loopback',action='store_true',help='Tag175: bounded BT RX to BT TX FIFO loopback with rollback')
    ap.add_argument('--dsp-pcm-capture',action='store_true',help='Tag177: four BT RX samples and verified rollback')
    ap.add_argument('--dsp-pcm-rolling',action='store_true',help='Tag179: rolling four-sample RX window with rollback')
    ap.add_argument('--codec-cache',action='store_true',help='Tag185: read-only codec register cache, no DSP patch')
    ap.add_argument('--dsp-pcm-crossbridge',action='store_true',help='Tag183: bounded codec/BT PCM bridge')
    ap.add_argument('--dsp-pcm-gain',action='store_true',help='Tag181: same FIFO loopback with scoped Mac unity volume')
    ap.add_argument('--codec-state',action='store_true',help='With --codec-cache: tag187 includes native codec control state')
    ap.add_argument('--codec-window',action='store_true',help='With --dsp-pcm-crossbridge: tag190 samples codec during active bridge')
    ap.add_argument('--route-fields',action='store_true',help='Tag194: native route fields with persistent restoration; no DSP patch')
    ap.add_argument('--route-crossbridge',action='store_true',help='Tag195: native route plus one guarded DSP codec/BT bridge')
    ap.add_argument("--sample-trace",action="store_true",help="Tag197: native route and one-shot last BT/microphone samples")
    ap.add_argument("--mic-tail",action="store_true",help="Tag199: one post-batch microphone sample with unchanged p11 loops")
    ap.add_argument("--mic-audible",action="store_true",help="Tag205: two-second p15 physical audio probe")
    ap.add_argument("--mic-long",action="store_true",help="Tag201: same mic-tail DSP code, 500ms active window")
    ap.add_argument("--pcm-line",action="store_true",help="Tag207: five-field route2 and guarded two-second p15 probe")
    ap.add_argument("--route-pcm-cache",action="store_true",help="Tag208: route2 plus full codec cache; no DSP bridge")
    ap.add_argument("--mic-cancel",action="store_true",help="p18: cancellable bounded audio with ordered stop")
    ap.add_argument("--mic-speaking",action="store_true",help="p17: five-second speech window with handset cue")
    ap.add_argument("--mic-input",action="store_true",help="Tag210: p16 input-state capture in active bridge window")
    ap.add_argument('--call-probe',action='store_true',help='Use tag217 p19 15-second call probe')
    ap.add_argument('--call-guard',action='store_true',help='Use tag218 p19 launcher with read-only guard diagnostic')
    ap.add_argument('--call-repeat',action='store_true',help='Use tag222 fresh p20 launcher and countdown')
    a=ap.parse_args()
    if a.call_repeat:a.call_guard=True
    if a.call_guard:a.call_probe=True
    if a.call_probe:a.mic_cancel=True
    if a.mic_cancel:a.mic_speaking=True
    if a.mic_speaking:a.mic_input=True
    if a.mic_input:a.pcm_line=True
    if a.route_pcm_cache:
        if a.pcm_line or a.mic_audible or a.mic_long or a.route_crossbridge:ap.error("Choose route PCM cache or DSP variant")
        a.route_fields=True
    if a.pcm_line:a.mic_audible=True
    if a.mic_audible:a.mic_long=True
    if a.mic_long:a.mic_tail=True
    if a.mic_tail and a.sample_trace:ap.error("Choose one trace variant")
    if a.mic_tail:a.route_crossbridge=True
    if a.sample_trace:a.route_crossbridge=True
    if a.route_crossbridge:
        a.route_fields=True;a.dsp_pcm_crossbridge=True;a.codec_window=True
    elif a.route_fields:a.codec_cache=True;a.codec_state=True
    if a.codec_window and not a.dsp_pcm_crossbridge:ap.error('--codec-window requires --dsp-pcm-crossbridge')
    if a.codec_state and not a.codec_cache:ap.error('--codec-state requires --codec-cache')
    if sum((a.pcm_read,a.dsp_read,a.dsp_block,a.dsp_same_value,a.dsp_pause,a.dsp_quiesce,a.dsp_name_marker,a.dsp_pcm_monitor,a.dsp_pcm_slot,a.dsp_pcm_loopback,a.dsp_pcm_capture,a.dsp_pcm_rolling,a.dsp_pcm_gain,a.dsp_pcm_crossbridge,a.codec_cache))>1:ap.error('Select one diagnostic worker')
    tag=215 if a.mic_cancel else 212 if a.mic_speaking else 210 if a.mic_input else 208 if a.route_pcm_cache else 207 if a.pcm_line else 205 if a.mic_audible else 201 if a.mic_long else 199 if a.mic_tail else 197 if a.sample_trace else 195 if a.route_crossbridge else 194 if a.route_fields else 190 if a.codec_window else 187 if a.codec_state else 185 if a.codec_cache else 183 if a.dsp_pcm_crossbridge else 181 if a.dsp_pcm_gain else 179 if a.dsp_pcm_rolling else 177 if a.dsp_pcm_capture else 175 if a.dsp_pcm_loopback else 173 if a.dsp_pcm_slot else 171 if a.dsp_pcm_monitor else 169 if a.dsp_name_marker else 167 if a.dsp_quiesce else 165 if a.dsp_pause else 163 if a.dsp_same_value else 161 if a.dsp_block else 158 if a.dsp_read else 146 if a.pcm_read else 135
    directory=ROOT/'build/bt-hf-mic-cancel-v1' if a.mic_cancel else ROOT/'build/bt-hf-route-mic-speaking-v1' if a.mic_speaking else ROOT/'build/bt-hf-route-mic-input-v1' if a.mic_input else ROOT/'build/bt-hf-route-pcm-cache-v1' if a.route_pcm_cache else ROOT/'build/bt-hf-route-pcm-line-v1' if a.pcm_line else ROOT/'build/bt-hf-route-mic-audible-v1' if a.mic_audible else ROOT/'build/bt-hf-route-mic-long-v1' if a.mic_long else ROOT/'build/bt-hf-route-mic-v1' if a.mic_tail else ROOT/'build/bt-hf-route-trace-v1' if a.sample_trace else ROOT/'build/bt-hf-route-crossbridge-v1' if a.route_crossbridge else ROOT/'build/bt-hf-route-fields-v2' if a.route_fields else ROOT/'build/bt-hf-dsp-pcm-codec-window-v1' if a.codec_window else ROOT/'build/bt-hf-codec-state-v1' if a.codec_state else ROOT/'build/bt-hf-codec-cache-v1' if a.codec_cache else ROOT/'build/bt-hf-dsp-pcm-crossbridge-v1' if a.dsp_pcm_crossbridge else ROOT/'build/bt-hf-dsp-pcm-gain-v1' if a.dsp_pcm_gain else ROOT/'build/bt-hf-dsp-pcm-rolling-v1' if a.dsp_pcm_rolling else ROOT/'build/bt-hf-dsp-pcm-capture-v1' if a.dsp_pcm_capture else ROOT/'build/bt-hf-dsp-pcm-loopback-v1' if a.dsp_pcm_loopback else ROOT/'build/bt-hf-dsp-pcm-slot-v1' if a.dsp_pcm_slot else ROOT/'build/bt-hf-dsp-pcm-monitor-v1' if a.dsp_pcm_monitor else ROOT/'build/bt-hf-dsp-name-marker-v1' if a.dsp_name_marker else ROOT/'build/bt-hf-dsp-pause-v2' if a.dsp_quiesce else ROOT/'build/bt-hf-dsp-pause-v1' if a.dsp_pause else ROOT/'build/bt-hf-dsp-same-value-v1' if a.dsp_same_value else ROOT/'build/bt-hf-dsp-block-bridge-v1' if a.dsp_block else ROOT/'build/bt-hf-dsp-bridge-v2' if a.dsp_read else ROOT/'build/bt-hf-pcm-bridge-v1' if a.pcm_read else OUT
    if a.call_probe:directory=ROOT/'build/bt-hf-call-probe-v1';tag=217
    if a.call_guard:directory=ROOT/'build/bt-hf-call-guard-v1';tag=218
    if a.call_repeat:directory=ROOT/'build/bt-hf-call-repeat-v1';tag=222
    snapshot=partial(globals()['snapshot'],expected_tag=tag)
    wait=partial(globals()['wait'],expected_tag=tag)
    blob=(directory/'capsule.ram').read_bytes();v=json.loads((directory/'verification.json').read_text())
    assert v['passed'] and v['launcher_sha256']==sha(blob);validate_package(blob)
    report={'action':a.action,'status':'started','flash_writes':False,'SCO':a.action.startswith('sco-'),'audio':False,'snapshots':[],'launcher_sha256':sha(blob)}
    path=ROOT/'reports'/('bt-hf-worker-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
    try:
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
        if not s or not s['open']:raise RuntimeError('Open RAM screen required')
        sid=s['sid']
        if a.action in ('probe','listen'):
            if s['mode'] not in (0,1):raise RuntimeError('Idle RAM screen required')
            p.upload(sid,blob);assert p.request(5,sid)==tag
            report['staged']=snapshot(p,sid)
            print('Worker allocation staged; starting OSE process',flush=True)
            report['worker_start']=snapshot(p,sid,13)
            report['ping']=wait(p,sid,lambda x:not x['busy'],report['snapshots'])
            report['start']=snapshot(p,sid,1)
            report['listening']=wait(p,sid,lambda x:x['phase']==3 and x['claimed'],report['snapshots'])
        elif a.action=='relisten':
            old=snapshot(p,sid);report['before_relisten']=old
            if any(old[k] for k in ('phase','error','busy','claimed','data_handle','peer_connection')):
                raise RuntimeError('Existing worker has not fully released its service')
            report['start']=snapshot(p,sid,1)
            report['listening']=wait(p,sid,lambda x:x['phase']==3 and x['claimed'],report['snapshots'])
            assert all(report['listening'][k]==old[k] for k in ('pid','code','crc'))
        elif a.action in ('status','incoming-status','policy-status','incoming-enable','incoming-disable','gate-status'):
            report['current']=snapshot(p,sid,{'incoming-status':5,'policy-status':7,'incoming-enable':8,'incoming-disable':9,'gate-status':10}.get(a.action,0))
            if a.action=='incoming-status':
                c=report['current'];c['subscription_phase']=c.pop('sco_phase');c['incoming_events']=c.pop('sco_status');flags=c.pop('sco_handle')
                c.update(incoming_link_type=flags&255,incoming_peer_matches=bool(flags&256),incoming_exclusive=bool(flags&512))
        elif a.action in ('sco-start','sco-stop'):report['current']=snapshot(p,sid,3 if a.action=='sco-start' else 4)
        if a.action in ('probe','stop'):
            report['cancel']=snapshot(p,sid,2)
            report['stopped']=wait(p,sid,lambda x:not x['busy'] and not x['claimed'] and not x['data_handle'],report['snapshots'])
            if a.route_fields:
                from bt_hf_route_fields_snapshot import wait as wait_route
                report['route_cleanup_snapshots']=[]
                report['route_cleanup']=wait_route(p,sid,0,report['route_cleanup_snapshots'],expected_tag=tag)
                if report['route_cleanup']['held']:raise RuntimeError('Route still held; retain launcher')
            voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
            p.upload(sid,voice);report['voice_restored_without_start']=True
        report['final_state']=p.state();report['status']='completed'
        visible={k:{f:v for f,v in report[k].items() if not f.startswith('peer_address_')}
                 for k in ('listening','current','stopped','final_state') if k in report}
        print(json.dumps(visible,indent=2))
    except BaseException as e:report.update(status='failed',error=str(e));raise
    finally:
        if serial:serial.close()
        report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
