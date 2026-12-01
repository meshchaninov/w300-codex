"""Observe APF selection across HFP/SCO/local AUC; never apply route or patch DSP.

Requires the existing tag201 HFP launcher listening. Uses a bounded eight-second
Mac stream; tone and scoped volume changes require explicit options. Never
changes default audio devices. HFP is stopped by the existing host after this
tool confirms AUC cleanup.
"""
import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from bt_hf_capsule_host import snapshot as hf_snapshot
from bt_hf_route_fields_snapshot import snapshot as route_snapshot, wait
from ram_loader_host import RamSerial, RamPhone, ROOT
from probe_coreaudio_sco import AUDIO_NAMES, close_local_audio, collect_audio, restore_mac_volume


def observe(read, refresh, gateway, start_audio, report, sleep=time.sleep, now=time.monotonic, hold_seconds=0, auc_delay=0, pre_inventory=None, main_polling=False):
    """Only HF status/gate/local AUC calls. No DSP requests or route writes."""
    report['before_gateway'] = refresh()
    if any(report['before_gateway'][k] for k in ('busy', 'held', 'guard', 'AUC_paths')):
        raise RuntimeError('Idle route required before observation')
    attempted = False
    audio = None
    active_since = None
    sco_since = None
    try:
        if pre_inventory is not None:
            report['pre_inventory'] = pre_inventory()
            report['after_pre_inventory'] = refresh()
        initial_hf = read(0)
        report['initial_hf'] = initial_hf
        if initial_hf.get('peer_connection',0) or initial_hf['sco_phase'] or initial_hf['hf_phase']:
            raise RuntimeError('Previous HFP connection is still active')
        read(8)
        gateway()
        end = now() + 21
        while now() < end:
            state = read(0)
            if main_polling:
                for cmd in (5,7,10):read(cmd)
                report.setdefault('main_poll_cache', []).append(list(read(17).values())[21:29])
                read(16)
            report.setdefault('HF_stages', []).append({k:state[k] for k in ('hf_phase','sco_phase')})
            if audio is not None and audio.poll() is not None:
                raise RuntimeError('Mac audio helper exited before observation completed')
            if state['sco_phase'] == 2 and sco_since is None:
                sco_since = now()
                report['at_SCO_open'] = refresh()
            if state['sco_phase'] == 2 and now()-sco_since >= auc_delay and 'before_local_AUC' not in report:
                report['before_local_AUC'] = refresh()
                attempted = True
                report['AUC_open_requested'] = read(14)
            if attempted:
                auc = dict(zip(AUDIO_NAMES, list(read(16).values())[21:29]))
                if auc['error'] or auc['phase'] == 4:
                    raise RuntimeError('Native AUC open failed')
                if auc['phase'] == 2:
                    current = refresh()
                    if active_since is None:
                        active_since = now()
                        report['with_local_AUC'] = current
                    report.setdefault('active_samples', []).append(dict(elapsed=now()-active_since,route=current))
                    if now()-active_since >= hold_seconds:
                        report['status'] = 'observed_without_DSP_or_route_writes'
                        return
            if state['hf_phase'] == 5 and audio is None:
                audio = start_audio()
            sleep(.8 if main_polling else .25)
        raise TimeoutError('SCO/AUC observation did not complete')
    finally:
        try:
            if attempted:
                close_local_audio(read, report, sleep=sleep)
                report['after_local_AUC_close'] = refresh()
        finally:
            collect_audio(audio, report, grace_seconds=10)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', required=True)
    ap.add_argument('--measure', action='store_true', help='Use the duplex Mac measurement helper; no tone or volume changes')
    ap.add_argument('--unity-volume', action='store_true', help='With --measure: temporarily use scoped device unity volume and verify restoration')
    ap.add_argument('--tone', action='store_true', help='With --measure: quiet continuous test tone; still no phone route or DSP writes')
    ap.add_argument('--auc-delay', type=float, choices=(0,1,2), default=0, help='Seconds from observed SCO open to local AUC request')
    ap.add_argument('--pre-inventory',action='store_true',help='Compare the main host pre-connection Mac audio inventory call')
    ap.add_argument('--main-polling',action='store_true',help='Compare the main host extra status reads and 800ms poll interval')
    args = ap.parse_args()
    if args.unity_volume and not args.measure:ap.error('--unity-volume requires --measure')
    if args.tone and not args.measure:ap.error('--tone requires --measure')
    report = dict(status='started', DSP_writes=False, route_field_writes=False,
                  flash_writes=False, route_snapshots=[],Mac_duplex_measurement=args.measure,
                  Mac_unity_volume=args.unity_volume,Mac_test_tone=args.tone,AUC_delay_seconds=args.auc_delay,
                  main_polling=args.main_polling)
    path = ROOT/'reports'/('sco-profile-stages-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    serial = RamSerial(args.port)
    try:
        p = RamPhone(serial); p.identify(); state = p.state()
        if not state or not state['open'] or state['mode'] != 2 or state['tag'] != 201:
            raise RuntimeError('Listening tag201 launcher required')
        sid = state['sid']; report['initial_loader'] = state
        def read(cmd):
            if cmd not in (0,5,7,8,10,14,15,16,17):
                raise ValueError('Command outside profile observation')
            return hf_snapshot(p, sid, cmd, expected_tag=201)
        def refresh():
            initial = route_snapshot(p, sid, expected_tag=201)
            if initial['busy'] or initial['held']:
                raise RuntimeError('Route operation is active')
            route_snapshot(p, sid, 63, expected_tag=201)
            return wait(p, sid, 0, report['route_snapshots'], expected_tag=201)
        def gateway():
            subprocess.run(['open','-n',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),
                '--args','--workdir',str(ROOT),'native-gateway'],check=True)
        def start_audio():
            binary = str(ROOT/('build/bluetooth/w300-audio-gain-measure' if args.measure else 'build/bluetooth/w300-coreaudio-probe'))
            inventory = subprocess.run([binary],capture_output=True,text=True,timeout=3)
            if inventory.returncode:
                return None
            command=[binary,'--measure' if args.measure else '--start-silence']
            if args.tone:command.append('--continuous-tone')
            if args.unity_volume:
                # The existing helper deliberately accepts only this prefix.
                report['volume_state_file']=str(path.with_name('coreaudio-sco-'+path.stem+'.volume.json'))
                command+=['--unity-volume','--volume-state-file',report['volume_state_file']]
            return subprocess.Popen(command,cwd=ROOT,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        def pre_inventory():
            result=subprocess.run([str(ROOT/'build/bluetooth/w300-audio-gain-measure')],capture_output=True,text=True,timeout=3)
            return dict(exit=result.returncode,stdout=result.stdout)
        observe(read, refresh, gateway, start_audio, report, hold_seconds=3,auc_delay=args.auc_delay,
                pre_inventory=pre_inventory if args.pre_inventory else None,main_polling=args.main_polling)
        print(json.dumps({k:report[k] for k in ('before_gateway','before_local_AUC','with_local_AUC','after_local_AUC_close')},indent=2))
    except BaseException as exc:
        report.update(status='failed', error=str(exc)); raise
    finally:
        try:
            if args.unity_volume:restore_mac_volume(report)
        except Exception as exc:
            report.update(status='volume_cleanup_not_confirmed',volume_cleanup_error=str(exc));raise
        finally:
            serial.close(); report['USB_released'] = True
            path.write_text(json.dumps(report,indent=2)+'\n'); print(path,flush=True)


if __name__ == '__main__':
    main()
