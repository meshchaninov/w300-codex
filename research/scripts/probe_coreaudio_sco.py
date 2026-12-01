"""One bounded Mac output-silence test, with phone incoming-event observation.

Requires an already installed/listening HF v15 RAM worker. Explicit --accept enables the peer-scoped SCO gate. No
flash, PCM peripheral or default-device writes. Explicit --dsp-same-value
performs one guarded write of unchanged DSP RAM settings. --dsp-pause and
--dsp-quiesce issue guarded native PCM stop/start commands, never code writes.
--dsp-name-marker writes and restores one letter of a diagnostic DSP name.
--dsp-pcm-monitor and later PCM probes temporarily patch the mono IRQ code
and verify rollback. --dsp-pcm-crossbridge tests codec/BT FIFO routing, without
claiming acoustic verification. The signed Mac app closes
its temporary Bluetooth connection after its existing 25 second test window.
"""
import argparse,json,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
from bt_hf_capsule_host import RamSerial,RamPhone,snapshot,ROOT
AUDIO_NAMES=('phase','error','tag','cancel','descriptor_low','descriptor_high','generation','reserved')
def collect_audio(audio,report,grace_seconds=0):
    """Reap once, including an exit that races with the outer deadline."""
    if audio and 'audio_output' not in report:
        if audio.poll() is None:
            if grace_seconds:
                try:
                    report['audio_output']=audio.communicate(timeout=grace_seconds)[0]
                    report['audio_exit']=audio.returncode
                    report['audio_completed_during_grace']=True
                    return
                except subprocess.TimeoutExpired:
                    report['audio_grace_expired']=True
            audio.terminate();report['audio_terminated_at_deadline']=True
        report['audio_output']=audio.communicate(timeout=5)[0];report['audio_exit']=audio.returncode

def restore_mac_volume(report,run=subprocess.run):
    """Independent readback/recovery after the audio process, before HF closes."""
    path=report.get('volume_state_file')
    if not path or not Path(path).exists():
        report['volume_recovery']='no_journal_no_volume_mutation'
        return
    result=run([str(ROOT/'build/bluetooth/w300-audio-gain-measure'),
                '--restore-volume-state-file',path],cwd=ROOT,capture_output=True,text=True,timeout=5)
    report['volume_recovery_output']=result.stdout
    report['volume_recovery_exit']=result.returncode
    if result.returncode:
        raise RuntimeError('W300 Mac volume restoration not confirmed; journal retained')
    rows=[json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
    if not any(row.get('event')=='volume_recovery' and row.get('restored') is True for row in rows):
        raise RuntimeError('Volume helper omitted independent restoration confirmation')
    report['volume_recovery']='restored_and_verified'

def close_local_audio(read,report,sleep=time.sleep):
    """Drain once, also after exceptions; never retry an ambiguous close."""
    def diag():return dict(zip(AUDIO_NAMES,list(read(16).values())[21:29]))
    current=diag();report['local_audio_cleanup_initial']=current
    if current['phase']==4:raise RuntimeError('AUC close failed; ownership retained')
    if current['phase']!=0:
        if 'local_audio_stop_requested' not in report:
            report['local_audio_stop_requested']='attempted'
            report['local_audio_stop_requested']=read(15)
        for _ in range(16):
            current=diag();report['local_audio_final']=current
            if current['phase']==0:break
            if current['phase']==4:raise RuntimeError('AUC close failed; ownership retained')
            sleep(.25)
    report['local_audio_final']=current
    if current['phase']!=0:raise RuntimeError('AUC close not confirmed; no automatic retry')
    report['audio_cache_after']=list(read(17).values())[21:29]

def main():
    from functools import partial
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);ap.add_argument('--accept',action='store_true');ap.add_argument('--cancel-active',action='store_true');ap.add_argument('--measure',action='store_true');ap.add_argument('--tone',action='store_true');ap.add_argument('--local-audio',action='store_true')
    ap.add_argument('--pcm-read',action='store_true',help='Read six fixed controller PCM config registers with tag146')
    ap.add_argument('--dsp-read',action='store_true',help='Read fixed DSP program sample via tag158 while local AUC is open')
    ap.add_argument('--dsp-index',type=int,choices=range(1,10),action='append',help='Subset of fixed DSP targets; repeat for multiple targets')
    ap.add_argument('--dsp-block',action='store_true',help='Capture a fixed DSP code/config region through tag161')
    ap.add_argument('--dsp-same-value',action='store_true',help='Explicit one-shot same-value DSP config write via tag163; no routing change')
    ap.add_argument('--dsp-pause',action='store_true',help='One source stop/resume with slot/recipe guards via tag165; sink stays active')
    ap.add_argument('--dsp-after-close',action='store_true',help='Read fixed config/counter/code regions after native local AUC closes; requires --dsp-block')
    ap.add_argument('--dsp-region',type=int,choices=range(1,5),action='append')
    ap.add_argument('--dsp-quiesce',action='store_true',help='Use tag167 for one source/sink pause and restore; no DSP code write')
    ap.add_argument('--dsp-name-marker',action='store_true',help='Tag169: paused diagnostic-name changed-value write and exact restore')
    ap.add_argument('--dsp-pcm-monitor',action='store_true',help='Tag171: temporary mono IRQ code monitor and verified rollback')
    ap.add_argument('--dsp-pcm-slot',action='store_true',help='Tag173: temporary second PCM slot configuration with rollback')
    ap.add_argument('--dsp-pcm-loopback',action='store_true',help='Tag175: bounded BT RX to BT TX FIFO loopback with rollback')
    ap.add_argument('--dsp-pcm-capture',action='store_true',help='Tag177: four BT RX samples and verified rollback')
    ap.add_argument('--dsp-pcm-rolling',action='store_true',help='Tag179: rolling four-sample RX window with rollback')
    ap.add_argument('--codec-cache',action='store_true',help='Tag185: compare codec RAM cache before/during/after AUC')
    ap.add_argument('--dsp-pcm-crossbridge',action='store_true',help='Tag183: bounded codec/BT PCM bridge with scoped Mac gain')
    ap.add_argument('--dsp-pcm-gain',action='store_true',help='Tag181: same FIFO loopback with scoped Mac unity volume')
    ap.add_argument('--codec-state',action='store_true',help='With --codec-cache: tag187 includes native codec control state')
    ap.add_argument('--codec-window',action='store_true',help='With --dsp-pcm-crossbridge: tag190 samples codec during active bridge')
    ap.add_argument('--route-fields',action='store_true',help='Tag194: native route fields with persistent restoration; no DSP patch')
    ap.add_argument('--route-crossbridge',action='store_true',help='Tag195: native route plus one guarded DSP codec/BT bridge')
    ap.add_argument("--sample-trace",action="store_true",help="Tag197: native route and one-shot last BT/microphone samples")
    ap.add_argument("--mic-tail",action="store_true",help="Tag199: one post-batch microphone sample with unchanged p11 loops")
    ap.add_argument("--mic-audible",action="store_true",help="Tag205: two-second p15 physical audio probe")
    ap.add_argument("--mic-long",action="store_true",help="Tag201: same mic-tail DSP code, 500ms active window")
    ap.add_argument('--route-preflight-only',action='store_true',help='With route variant: verify route readiness only; never apply route fields or trigger DSP')
    ap.add_argument("--pcm-line",action="store_true",help="Tag207: five-field route2 and guarded two-second p15 probe")
    ap.add_argument('--route-apply-only',action='store_true',help='Exercise route apply and restore while AUC/SCO open; no DSP patch')
    ap.add_argument("--route-pcm-cache",action="store_true",help="Tag208: route2 plus full codec cache; no DSP bridge")
    ap.add_argument("--mic-cancel",action="store_true",help="p18: cancel while DSP bridge is active; ordered device cleanup")
    ap.add_argument("--mic-speaking",action="store_true",help="p17: five-second speech window with handset cue")
    ap.add_argument("--mic-input",action="store_true",help="Tag210: p16 input-state capture in active bridge window")
    a=ap.parse_args()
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
    if a.route_apply_only and (not a.route_fields or a.route_preflight_only):ap.error('--route-apply-only requires route variant and excludes preflight-only')
    if a.route_preflight_only and not a.route_fields:ap.error('--route-preflight-only requires a route variant')
    if a.codec_window and not a.dsp_pcm_crossbridge:ap.error('--codec-window requires --dsp-pcm-crossbridge')
    if a.codec_state and not a.codec_cache:ap.error('--codec-state requires --codec-cache')
    if a.dsp_region and not a.dsp_block:ap.error('--dsp-region requires --dsp-block')
    if a.dsp_after_close:ap.error('Idle DSP read disabled: live test left the window busy until handset reboot; keep AUC open')
    if a.dsp_index and not a.dsp_read:ap.error('--dsp-index requires --dsp-read')
    if sum((a.pcm_read,a.dsp_read,a.dsp_block,a.dsp_same_value,a.dsp_pause,a.dsp_quiesce,a.dsp_name_marker,a.dsp_pcm_monitor,a.dsp_pcm_slot,a.dsp_pcm_loopback,a.dsp_pcm_capture,a.dsp_pcm_rolling,a.dsp_pcm_gain,a.dsp_pcm_crossbridge,a.codec_cache))>1:ap.error('Select one diagnostic worker')
    if (a.dsp_read or a.dsp_block or a.dsp_same_value or a.dsp_pause or a.dsp_quiesce or a.dsp_name_marker or a.dsp_pcm_monitor or a.dsp_pcm_slot or a.dsp_pcm_loopback or a.dsp_pcm_capture or a.dsp_pcm_rolling or a.dsp_pcm_gain or a.dsp_pcm_crossbridge) and not a.local_audio:ap.error('DSP diagnostics require --local-audio')
    tag=215 if a.mic_cancel else 212 if a.mic_speaking else 210 if a.mic_input else 208 if a.route_pcm_cache else 207 if a.pcm_line else 205 if a.mic_audible else 201 if a.mic_long else 199 if a.mic_tail else 197 if a.sample_trace else 195 if a.route_crossbridge else 194 if a.route_fields else 190 if a.codec_window else 187 if a.codec_state else 185 if a.codec_cache else 183 if a.dsp_pcm_crossbridge else 181 if a.dsp_pcm_gain else 179 if a.dsp_pcm_rolling else 177 if a.dsp_pcm_capture else 175 if a.dsp_pcm_loopback else 173 if a.dsp_pcm_slot else 171 if a.dsp_pcm_monitor else 169 if a.dsp_name_marker else 167 if a.dsp_quiesce else 165 if a.dsp_pause else 163 if a.dsp_same_value else 161 if a.dsp_block else 158 if a.dsp_read else 146 if a.pcm_read else 135
    snapshot=partial(globals()['snapshot'],expected_tag=tag)
    from bt_hf_pcm_snapshot import read as read_pcm
    from bt_hf_dsp_snapshot import read as read_dsp
    from bt_hf_dsp_block_snapshot import capture as capture_block,download as download_block
    from bt_hf_dsp_same_value_snapshot import run as same_value
    from bt_hf_dsp_pause_snapshot import run as source_pause
    if a.dsp_quiesce:
        from bt_hf_dsp_quiesce_snapshot import run as source_pause
    if a.dsp_name_marker:
        from bt_hf_dsp_name_marker_snapshot import run as source_pause
    if a.dsp_pcm_monitor:
        from bt_hf_dsp_pcm_monitor_snapshot import run as source_pause
    if a.dsp_pcm_slot:
        from bt_hf_dsp_pcm_slot_snapshot import run as source_pause
    if a.dsp_pcm_loopback:
        from bt_hf_dsp_pcm_loopback_snapshot import run as source_pause
    if a.dsp_pcm_capture:
        from bt_hf_dsp_pcm_capture_snapshot import run as source_pause
    if a.dsp_pcm_rolling:
        from bt_hf_dsp_pcm_rolling_snapshot import run as source_pause
    if a.dsp_pcm_gain:
        from bt_hf_dsp_pcm_gain_snapshot import run as source_pause
    if a.dsp_pcm_crossbridge:
        if a.codec_window:
            from bt_hf_dsp_pcm_codec_window_snapshot import run as source_pause
            source_pause=partial(source_pause,expected_tag=tag)
        else:
            from bt_hf_dsp_pcm_crossbridge_snapshot import run as source_pause
    if a.mic_cancel:
        from bt_hf_mic_cancel_snapshot import run as source_pause
    if a.codec_cache and not a.local_audio:ap.error('--codec-cache requires --local-audio')
    if a.local_audio and not a.measure:ap.error('--local-audio requires --measure')
    if a.tone and not a.measure:ap.error('--tone requires --measure')
    report={'flash_writes':False,'steps':[],'audio':'bounded input-level measurement and quiet tone' if (a.tone or a.dsp_pcm_loopback or a.dsp_pcm_capture or a.dsp_pcm_rolling or a.dsp_pcm_gain or a.dsp_pcm_crossbridge) else 'bounded input-level measurement' if a.measure else 'output silence only','incoming_accept':a.accept}
    report['route_preflight_only']=a.route_preflight_only
    path=ROOT/'reports'/('coreaudio-sco-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    audio=None;serial=None;opened_at=None;local_audio_attempted=False;cleanup_error=None
    def inventory():
        return subprocess.run([str(ROOT/('build/bluetooth/w300-audio-gain-measure' if (a.dsp_pcm_gain or a.dsp_pcm_crossbridge) else 'build/bluetooth/w300-audio-rolling-measure' if a.dsp_pcm_rolling else 'build/bluetooth/w300-audio-loopback-measure' if (a.dsp_pcm_loopback or a.dsp_pcm_capture) else 'build/bluetooth/w300-audio-measure' if a.measure else 'build/bluetooth/w300-coreaudio-probe'))],cwd=ROOT,capture_output=True,text=True,timeout=3)
    try:
        report['before']=inventory().stdout
        serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state()
        if not s or not s['open'] or s['tag']!=tag or s['mode']!=2:raise RuntimeError('Expected verified HF launcher')
        sid=s['sid'];report['initial']=snapshot(p,sid)
        if a.codec_cache:
            from bt_hf_codec_cache_snapshot import read
            from functools import partial
            read_codec=partial(read,include_state=a.codec_state,expected_tag=tag)
            report['codec_before']=read_codec(p,sid)
        if a.pcm_read:
            report['pcm_snapshots']=[]
            report['pcm_before']=read_pcm(p,sid,report['pcm_snapshots'])
        if a.accept:report['armed']=snapshot(p,sid,8)
        subprocess.run(['open','-n',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),'--args','--workdir',str(ROOT),'native-gateway'],check=True)
        end=time.monotonic()+21
        while time.monotonic()<end:
            s=snapshot(p,sid);d=snapshot(p,sid,5);g=snapshot(p,sid,7);gate=snapshot(p,sid,10)
            report['steps'].append({'state':s,'incoming':{'phase':d['sco_phase'],'events':d['sco_status'],
                'link_type':d['sco_handle']&255,'peer_matches':bool(d['sco_handle']&256),'exclusive':bool(d['sco_handle']&512)},'gate':{'mode':gate['sco_status'],'accepts':gate['sco_handle'],'suppressed':gate['peer_connection'],'decision':gate['peer_address_low'],'error':gate['peer_opens']},'stock_policy':{'active':g['sco_phase'],'calls':g['sco_status'],'peer_matches':g['sco_handle'],'caller':g['peer_connection'],'error':g['peer_address_low']}})
            if s['sco_phase']==2 and opened_at is None:opened_at=time.monotonic()
            if a.pcm_read and s['sco_phase']==2 and 'pcm_sco' not in report:
                report['pcm_sco']=read_pcm(p,sid,report['pcm_snapshots'])
            if a.local_audio:
                names=AUDIO_NAMES
                def diagnostic(cmd):
                    v=snapshot(p,sid,cmd);return list(v.values())[21:29]
                if opened_at is not None and s['sco_phase']==2 and time.monotonic()-opened_at>=1 and 'local_audio_requested' not in report:
                    report['audio_cache_before']=diagnostic(17)
                    local_audio_attempted=True
                    report['local_audio_requested']=dict(zip(names,diagnostic(14)))
                    print('Requested quiet local AUC baseline while SCO is open',flush=True)
                report['steps'][-1]['audio_path']=dict(zip(names,diagnostic(16)))
                report['steps'][-1]['audio_cache']=diagnostic(17)
                if a.route_fields and report['steps'][-1]['audio_path']['phase']==2 and 'route_apply_attempted' not in report and not report.get('route_preflight_completed'):
                    from bt_hf_route_fields_snapshot import apply, preflight
                    report['route_apply_started_monotonic']=time.monotonic()
                    if a.route_preflight_only:
                        preflight(p,sid,report,expected_tag=tag)
                        report['route_preflight_completed']=True
                    else:apply(p,sid,report,expected_tag=tag)
                    report['route_apply_completed_monotonic']=time.monotonic()
                    print('Route preflight passed; no route/DSP writes' if a.route_preflight_only else 'Native route applied while SCO and local AUC are active',flush=True)
                if a.codec_cache and report['steps'][-1]['audio_path']['phase']==2 and 'codec_active' not in report:
                    report['codec_active']=read_codec(p,sid)
                    print('Captured codec RAM cache while local AUC is open',flush=True)
                if not (a.route_preflight_only or a.route_apply_only) and (a.dsp_pause or a.dsp_quiesce or a.dsp_name_marker or a.dsp_pcm_monitor or a.dsp_pcm_slot or a.dsp_pcm_loopback or a.dsp_pcm_capture or a.dsp_pcm_rolling or a.dsp_pcm_gain or a.dsp_pcm_crossbridge) and report['steps'][-1]['audio_path']['phase']==2 and 'dsp_pause_attempted' not in report:
                    if snapshot(p,sid)['sco_phase']!=2:raise RuntimeError('SCO closed before source probe')
                    report['dsp_pause_attempted']=True;report['dsp_pause_snapshots']=[]
                    report['dsp_pause_started_monotonic']=time.monotonic()
                    try:
                        report['dsp_pause']=source_pause(p,sid,report['dsp_pause_snapshots'])
                    finally:
                        report['dsp_pause_returned_monotonic']=time.monotonic()
                    report['dsp_pause']['SCO_open_after']=snapshot(p,sid)['sco_phase']==2
                    if a.mic_cancel:
                        report['ordered_stop_verified']=report['dsp_pause']['ordered_stop_verified']
                        print('Active DSP cancellation and ordered route/HFP close verified',flush=True)
                        break
                    print('Codec/BT bridge code restored; acoustic verification pending' if a.dsp_pcm_crossbridge else 'FIFO loopback restored; scoped gain audio verification pending' if (a.dsp_pcm_gain or a.dsp_pcm_crossbridge) else 'Rolling RX capture restored; inspect batch count and samples' if a.dsp_pcm_rolling else 'Four-sample RX capture restored; inspect samples' if a.dsp_pcm_capture else 'BT FIFO loopback probe restored; audio verification pending' if a.dsp_pcm_loopback else 'Temporary PCM slot and original code restored' if a.dsp_pcm_slot else 'PCM monitor executed and original code restored' if a.dsp_pcm_monitor else 'Native PCM pause/resume and unchanged configuration verified',flush=True)
                if a.dsp_same_value and report['steps'][-1]['audio_path']['phase']==2 and 'dsp_same_value_attempted' not in report:
                    if snapshot(p,sid)['sco_phase']!=2:raise RuntimeError('SCO closed before same-value probe')
                    report['dsp_same_value_attempted']=True;report['dsp_same_value_snapshots']=[]
                    report['dsp_same_value']=same_value(p,sid,report['dsp_same_value_snapshots'])
                    report['dsp_same_value']['SCO_open_after']=snapshot(p,sid)['sco_phase']==2
                    print('One same-value DSP transaction and unchanged recipe/neighbors verified',flush=True)
                if a.pcm_read and report['steps'][-1]['audio_path']['phase']==2 and 'pcm_sco_local_audio' not in report:
                    report['pcm_sco_local_audio']=read_pcm(p,sid,report['pcm_snapshots'])
                if a.dsp_block and report['steps'][-1]['audio_path']['phase']==2 and 'dsp_blocks' not in report:
                    report['dsp_blocks']=[];report['dsp_block_snapshots']=[]
                    for index in (a.dsp_region or [1]):
                        if snapshot(p,sid)['sco_phase']!=2 or diagnostic(16)[0]!=2:
                            report['dsp_block_stopped']='SCO/local audio no longer open';break
                        meta=capture_block(p,sid,index,report['dsp_block_snapshots'])
                        meta['SCO_open_after_capture']=snapshot(p,sid)['sco_phase']==2
                        block=download_block(p,sid,meta);report['dsp_blocks'].append(block)
                        print('DSP region %d: %d bytes, SHA256 %s'%(index,block['pairs']*4,block['sha256']),flush=True)
                        if not meta['SCO_open_after_capture']:break
                if a.dsp_read and report['steps'][-1]['audio_path']['phase']==2 and 'dsp_sco_local_audio' not in report:
                    report['dsp_snapshots']=[]
                    # Nine fixed read pairs, no DSP memory writes. Each callback
                    # and its read window must be closed before the next one.
                    report['dsp_sco_local_audio']=[]
                    for index in (a.dsp_index or range(1,10)):
                        before=snapshot(p,sid)
                        if before['sco_phase']!=2 or diagnostic(16)[0]!=2:
                            report['dsp_read_stopped']='SCO/local audio no longer open';break
                        sample=read_dsp(p,sid,report['dsp_snapshots'],index=index)
                        sample['SCO_open_after']=snapshot(p,sid)['sco_phase']==2
                        report['dsp_sco_local_audio'].append(sample)
                        print('DSP word %04x = %08x'%(sample['address'],sample['data']),flush=True)
                        if not sample['SCO_open_after']:break
            if a.cancel_active and opened_at is not None and audio is not None and time.monotonic()-opened_at>=2 and 'cancel_requested' not in report:
                report['cancel_requested']=snapshot(p,sid,2)
                print('Requested cleanup while SCO was open',flush=True)
            if s['hf_phase']==5 and audio is None:
                probe=inventory()
                if probe.returncode==0:
                    report['connected_inventory']=probe.stdout
                    command=[str(ROOT/('build/bluetooth/w300-audio-gain-measure' if (a.dsp_pcm_gain or a.dsp_pcm_crossbridge) else 'build/bluetooth/w300-audio-rolling-measure' if a.dsp_pcm_rolling else 'build/bluetooth/w300-audio-loopback-measure' if (a.dsp_pcm_loopback or a.dsp_pcm_capture) else 'build/bluetooth/w300-audio-measure')),'--measure']+(['--tone'] if a.tone else []) if a.measure else [str(ROOT/'build/bluetooth/w300-coreaudio-probe'),'--start-silence']
                    if a.dsp_pcm_loopback or a.dsp_pcm_capture or a.dsp_pcm_rolling or a.dsp_pcm_gain or a.dsp_pcm_crossbridge:
                        report['capture_file']=str(path.with_suffix('.f32'))
                        command+=['--continuous-tone','--capture-file',report['capture_file']]
                    if a.dsp_read or a.dsp_block or (a.mic_speaking and not a.mic_cancel):command.append('--diagnostic-window')
                    if (a.dsp_pcm_gain or a.dsp_pcm_crossbridge) and not a.mic_cancel:
                        report['volume_state_file']=str(path.with_suffix('.volume.json'))
                        command+=['--unity-volume','--volume-state-file',report['volume_state_file']]
                    report['audio_process_started_monotonic']=time.monotonic()
                    audio=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                    print(('Sixteen' if a.dsp_read or a.dsp_block or (a.mic_speaking and not a.mic_cancel) else 'Eight')+'-second CoreAudio measurement started' if a.measure else 'Eight-second CoreAudio silence probe started',flush=True)
            if audio is not None and audio.poll() is not None:
                report['audio_output']=audio.communicate()[0];report['audio_exit']=audio.returncode
                print(report['audio_output'],flush=True);print(report['steps'][-1]['incoming'],flush=True);print(report['steps'][-1]['stock_policy'],flush=True);print(report['steps'][-1]['gate'],flush=True);print({k:s[k] for k in ('sco_phase','sco_status','sco_handle','ignored')},flush=True);break
            time.sleep(.8)
        if report.get('ordered_stop_verified'):report['status']='ordered_audio_stop_verified'
        elif audio is None:report['status']='target_audio_not_available'
        elif audio.poll() is None:report['status']='timeout'
        elif audio.returncode:report['status']='audio_probe_failed'
        else:report['status']='probe_finished_not_duplex_verification'
    except BaseException as exc:
        if getattr(exc,'program_unconfirmed',False):report['DSP_program_state_unconfirmed']=True
        report.update(status='failed',error=str(exc));raise
    finally:
        try:
            if local_audio_attempted and not report.get('DSP_program_state_unconfirmed') and not report.get('ordered_stop_verified'):
                try:
                    if (a.pcm_line or a.route_pcm_cache) and report.get('route_apply_attempted'):
                        from bt_hf_route_fields_snapshot import release_pcm_line
                        release_pcm_line(p,sid,report,expected_tag=tag)
                    close_local_audio(lambda cmd:snapshot(p,sid,cmd),report)
                    if a.route_fields and report.get('route_apply_attempted'):
                        from bt_hf_route_fields_snapshot import restore
                        restore(p,sid,report,expected_tag=tag)
                    if a.codec_cache:report['codec_after']=read_codec(p,sid)
                except Exception as exc:
                    cleanup_error=exc;report['audio_cleanup_error']=str(exc);report['status']='cleanup_not_confirmed'
                if a.dsp_after_close and cleanup_error is None and report.get('status')!='failed':
                    try:
                        report['dsp_after_close']=[];report['dsp_after_close_snapshots']=[]
                        for index in (2,3,3,1):
                            if diagnostic(16)[0]!=0:raise RuntimeError('Local AUC reopened before idle DSP read')
                            meta=capture_block(p,sid,index,report['dsp_after_close_snapshots'])
                            block=download_block(p,sid,meta);report['dsp_after_close'].append(block)
                            print('After AUC close: DSP region %d, SHA256 %s'%(index,block['sha256']),flush=True)
                    except Exception as exc:
                        report['dsp_after_close_error']=str(exc);report['status']='idle_DSP_read_not_confirmed'
            # Reap also when exit raced with the last loop/deadline check.
            try:
                collect_audio(audio,report,grace_seconds=10 if a.route_fields else 0)
            finally:
                if a.dsp_pcm_gain or a.dsp_pcm_crossbridge:
                    try:restore_mac_volume(report)
                    except Exception as exc:
                        cleanup_error=exc;report['volume_cleanup_error']=str(exc);report['status']='volume_cleanup_not_confirmed'
        finally:
            if serial:
                report['status_query_retries']=getattr(p,'hf_status_retries',0)
                serial.close()
            path.write_text(json.dumps(report,indent=2)+'\n');print(path,flush=True)
        if cleanup_error is not None:raise cleanup_error
if __name__=='__main__':main()
