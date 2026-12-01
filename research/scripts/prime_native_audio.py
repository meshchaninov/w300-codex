"""Run the verified RAM recorder to completion without starting MP3 playback.

Uses the native recorder lifecycle to leave the previous playback DSP image.
The next DSP operation must still verify its exact image and configuration.
No direct DSP writes, Bluetooth calls, transcription, or recording download.
"""
import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from ram_loader_host import RamSerial, RamPhone, ROOT
from ram_voice_host import VoicePhone
from bt_capsule_host import VOICE_SHA


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', required=True)
    args = ap.parse_args()
    blob = (ROOT / 'build/ram-loader/voice.ram').read_bytes()
    assert hashlib.sha256(blob).hexdigest() == VOICE_SHA
    path = ROOT / 'reports' / ('native-record-prime-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    report = {'status': 'starting', 'flash_writes': False, 'direct_DSP_writes': False,
              'microphone': True, 'playback': False, 'audio_downloaded': False,
              'voice_sha256': VOICE_SHA, 'states': []}
    serial = RamSerial(args.port)
    started = False
    try:
        ram = RamPhone(serial)
        ram.identify()
        state = ram.state()
        report['initial_state'] = state
        if not state or not state['open'] or state['mode'] not in (0, 1):
            raise RuntimeError('Idle open RAM screen required')
        sid = state['sid']
        ram.upload(sid, blob)
        assert ram.request(5, sid) == 100
        started = True
        phone = VoicePhone(ram, sid)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            state = phone.state()
            report['states'].append(state)
            if state['state'] == 2:
                if state['size'] < 100:
                    raise RuntimeError('Native recorder produced no usable file')
                break
            if state['state'] != 1:
                raise RuntimeError('Native recording failed: ' + str(state))
            time.sleep(.5)
        else:
            raise TimeoutError('Native recording did not complete')
        ram.stop(sid)
        started = False
        report['final_state'] = ram.state()
        if report['final_state']['mode'] != 1:
            raise RuntimeError('Recorder cleanup not confirmed')
        report['status'] = 'completed'
        print('Native recording finished and stopped; no playback. DSP identity must be rechecked.')
    except BaseException as exc:
        report.update(status='failed', error=str(exc))
        raise
    finally:
        if started:
            try:
                current = ram.state()
                if current and current['sid'] == sid and current['open'] and current['tag'] == 100:
                    ram.stop(sid)
                    report['cleanup_state'] = ram.state()
            except Exception as exc:
                report['cleanup_error'] = str(exc)
        serial.close()
        report['USB_released'] = True
        path.write_text(json.dumps(report, indent=2) + '\n')
        print(path)


if __name__ == '__main__':
    main()
