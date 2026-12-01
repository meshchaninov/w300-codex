"""Ping or bounded native route field apply/restore test. No Bluetooth or DSP patch."""
import argparse
import json
import struct
import time
from datetime import datetime, timezone
from build_route_capsule import OUT
from build_ram_loader import ROOT, sha
from ram_loader_host import RamSerial, RamPhone, validate_package
from bt_capsule_host import VOICE_SHA

FIELDS = ('phase','tag','error','native_status','outcome','ignored','busy','cancel','held',
          'apply_sends','restore_sends','auc_pid','backup_kind','current_kind','guard',
          'codec_c5_c9_cc','AUC_paths','generation','backup_TXGC','backup_MIC1','backup_BEARP','backup_BEARN',
          'step','touched','desired_earpiece','audio_flags')


PCM_FIELDS = FIELDS + ('backup_PCMO_TRISTATE','expected_PCMO_TRISTATE')

def snapshot(ram, sid, command=0, expected_tag=192):
    state = ram.state()
    if not state or state['sid'] != sid or not state['open'] or state['mode'] != 2 or state['tag'] != expected_tag:
        raise RuntimeError('Route module/session changed')
    n = ram.request(8, sid, 1, command << 8, *([0] * 31))
    reply = ram.command(9, sid, ram.last_sequence)
    fields = PCM_FIELDS if expected_tag == 206 else FIELDS
    if n != (len(fields)+3)*4 or not reply.startswith('+ERAM:D,'):
        raise RuntimeError('Invalid profile snapshot')
    data = bytes.fromhex(reply.split(',')[1])
    values = struct.unpack('<'+str(len(fields)+3)+'I', data)
    result = dict(zip(fields, values))
    result.update(pid=values[-3], code=values[-2], crc=values[-1])
    return result


def wait(ram, sid, phase, log, expected_tag=192):
    for _ in range(40):
        s = snapshot(ram, sid, expected_tag=expected_tag); log.append(s)
        if s['phase'] == 5:
            raise RuntimeError('Native profile state pinned; no retry: ' + str(s))
        if s['phase'] == phase and (phase != 0 or not s['busy']):
            return s
        time.sleep(.2)
    raise TimeoutError('Route operation pending; no retry or forced module replacement')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', required=True)
    ap.add_argument('--cycle', action='store_true', help='Apply four route fields, check desired state, then restore')
    ap.add_argument('--pcm-line', action='store_true', help='Use isolated v2 with field51 and staged restoration')
    args = ap.parse_args()
    OUT=ROOT/'build/route-capsule-v2' if args.pcm_line else globals()['OUT']
    tag=206 if args.pcm_line else 192
    def read(ram,sid,command=0):return snapshot(ram,sid,command,expected_tag=tag)
    def until(ram,sid,phase,log):return wait(ram,sid,phase,log,expected_tag=tag)
    blob = (OUT / 'capsule.ram').read_bytes(); voice = (ROOT / 'build/ram-loader/voice.ram').read_bytes()
    verification = json.loads((OUT / 'verification.json').read_text())
    assert verification['passed'] and verification['launcher_sha256'] == sha(blob) and sha(voice) == VOICE_SHA
    validate_package(blob)
    path = ROOT / 'reports' / ('route-capsule-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    report = dict(status='starting', flash_writes=False, direct_DSP_writes=False,
                  route_cycle=args.cycle, launcher_sha256=sha(blob), snapshots=[])
    serial = RamSerial(args.port); started = False; restore_requested = False
    try:
        ram = RamPhone(serial); ram.identify(); state = ram.state(); report['initial'] = state
        if not state or not state['open'] or state['mode'] not in (0,1):
            raise RuntimeError('Idle open RAM screen required')
        sid = state['sid']; ram.upload(sid, blob); assert ram.request(5, sid) == tag; started = True
        report['ping'] = until(ram, sid, 0, report['snapshots'])
        if args.cycle:
            baseline = report['ping']
            if baseline['guard'] or baseline['AUC_paths'] or baseline['current_kind'] not in ((1,2,3) if args.pcm_line else (1,2)):
                raise RuntimeError('Existing native owner/route/profile prevents experiment: ' + str(baseline))
            report['apply'] = read(ram, sid, 1)
            report['active'] = until(ram, sid, 2, report['snapshots'])
            active = report['active']
            if active['error'] or active['native_status'] or active['guard'] or active['current_kind'] != baseline['current_kind']:
                raise RuntimeError('Native profile application not confirmed')
            c5, c9, cc = [(active['codec_c5_c9_cc'] >> shift) & 255 for shift in (0,8,16)]
            if (c5 & 0xf8) != 0x90 or active['desired_earpiece'] != 0x0204:
                raise RuntimeError('Native route fields did not reach requested values')
            if args.pcm_line and (c9&4 or active['expected_PCMO_TRISTATE']):
                raise RuntimeError('Native PCM output field did not reach requested value')
            report['route_cache'] = dict(MIC1_TXGAIN=(c5>>3)&7, BEARP_INSEL=(cc>>2)&3, BEARN_INSEL=cc&3,
                                         PCMO_TRISTATE=bool(c9&4), desired_BEARP=active['desired_earpiece']&255,
                                         desired_BEARN=active['desired_earpiece']>>8, physical_readback=False)
            restore_requested = True; report['restore_request'] = read(ram, sid, 2)
            report['restored'] = until(ram, sid, 0, report['snapshots'])
            if (report['restored']['error'] or report['restored']['current_kind'] != baseline['current_kind']
                or report['restored']['codec_c5_c9_cc'] != baseline['codec_c5_c9_cc']
                or report['restored']['desired_earpiece'] != baseline['desired_earpiece']):
                raise RuntimeError('Original profile not confirmed restored')
        ram.upload(sid, voice); started = False
        report['final_state'] = ram.state(); report['status'] = 'completed'
        print(json.dumps({k:report[k] for k in ('ping','active','route_cache','restored','final_state') if k in report}, indent=2))
    except BaseException as exc:
        report.update(status='failed', error=str(exc)); raise
    finally:
        if started:
            try:
                if not restore_requested:
                    restore_requested = True; report['cleanup_request'] = read(ram, sid, 2)
                report['cleanup'] = until(ram, sid, 0, report['snapshots'])
                ram.upload(sid, voice); report['cleanup_state'] = ram.state()
            except Exception as exc:
                report['cleanup_error'] = str(exc)
        serial.close(); report['USB_released'] = True
        path.write_text(json.dumps(report, indent=2) + '\n'); print(path)


if __name__ == '__main__':
    main()
