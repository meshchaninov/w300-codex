"""Explicit, single-transfer OBEX diagnostic; never a streaming/polling loop.

During the old repeated-GET test the user reported a notification flood and freeze.
Successful GET alone does not establish audio/USB coexistence. Do not use this
as the thin-client transport. No phone I/O occurs without --single-read.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
from datetime import datetime, timezone

from se_obex import Obex

ROOT = Path(__file__).resolve().parents[1]

def read_once(port, expected, client=Obex):
    """One file GET in one short session, with no retries, including on error."""
    with client(port) as phone:
        for folder in ('Память телефона', 'Звуки'): phone.setpath(folder)
        started = time.monotonic()
        data = phone.get('codex-reply-01.mp3')
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Reply changed during read-only test')
        return {'get_seconds': time.monotonic() - started, 'bytes': len(data)}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='/dev/cu.usbmodem21304')
    parser.add_argument('--wait', type=int, default=300)
    parser.add_argument('--single-read', action='store_true',
                        help='Explicitly request exactly one file GET; may show a phone notification')
    args = parser.parse_args()
    if not args.single_read:
        parser.error('Repeated-GET probing disabled after handset freeze; use --single-read only for a coordinated diagnostic')
    if not 0 <= args.wait <= 300: parser.error('--wait must be between 0 and 300 seconds')
    # Validate local prerequisites before opening the handset port.
    expected = json.loads((ROOT / 'build/voice/reply-slot.json').read_text())['sha256']
    report = {'status': 'waiting_for_usb', 'read_only': True,
              'phone_playback_confirmed': False, 'max_file_gets': 1, 'samples': []}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    path = ROOT / 'reports' / f'usb-coexist-single-{stamp}.json'
    def save(): path.write_text(json.dumps(report, indent=2) + '\n')
    save()
    print('Waiting for running W300 in Phone USB mode; no flash operations.', flush=True)
    deadline = time.monotonic() + args.wait
    while not Path(args.port).exists():
        if time.monotonic() >= deadline:
            report['status'] = 'device_wait_timeout'; save(); return
        time.sleep(1)
    try:
        report['status'] = 'single_read_started'; save()
        report['samples'].append(read_once(args.port, expected))
        report['status'] = 'single_usb_read_verified_audio_unconfirmed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        save()
        print(json.dumps({'status': report['status'], 'samples': len(report['samples'])}), flush=True)

if __name__ == '__main__': main()
