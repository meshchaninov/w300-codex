"""Transfer explicitly named Codex audio probes using the running phone's USB OBEX.

This is a file-based audio experiment, not a live PCM stream. Run record on
the handset first; this utility never starts the microphone itself.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET
from se_obex import Obex

ROOT = Path(__file__).resolve().parents[1]

def validate_amr(data):
    if not data.startswith(b'#!AMR\n'):
        raise ValueError('Expected AMR-NB recording')
    # Frame sizes include the TOC byte; reject truncated/reserved frames.
    sizes = (13, 14, 16, 18, 20, 21, 27, 32, 6, 7, 6, 6, None, None, None, 1)
    offset, frames = 6, 0
    while offset < len(data):
        toc = data[offset]
        size = sizes[(toc >> 3) & 15]
        if toc & 0x83 or size is None or offset + size > len(data):
            raise ValueError('Malformed or truncated AMR frame')
        offset += size
        frames += 1
    if not frames:
        raise ValueError('Empty AMR recording')
    return {'codec': 'AMR-NB', 'sample_rate': 8000, 'channels': 1,
            'frames': frames, 'duration_seconds': frames * 0.02}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='/dev/cu.usbmodem21304')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('list-probes')
    get = sub.add_parser('get-mic')
    get.add_argument('--name', default='codex-mic.amr')
    get.add_argument('--storage', choices=('phone', 'card'), default='phone')
    put = sub.add_parser('put-reply')
    put.add_argument('file', type=Path)
    args = parser.parse_args()
    if args.command == 'get-mic' and not re.fullmatch(r'codex-mic[\w.-]*\.amr', args.name):
        parser.error('Record and name the new test file codex-mic.amr first')
    if args.command == 'put-reply' and not re.fullmatch(r'codex-(reply|echo)[\w.-]*\.(mp3|wav|amr)', args.file.name):
        parser.error('Reply basename must be codex-reply… or codex-echo…')
    report = {'command': args.command, 'transport': 'USB serial OBEX', 'live_stream': False}
    with Obex(args.port) as phone:
        folders = ('Memory Stick', 'MSSEMC', 'Media files', 'audio') if getattr(args, 'storage', 'phone') == 'card' else ('Память телефона', 'Звуки')
        for folder in folders:phone.setpath(folder)
        report['remote_folder'] = '/'.join(folders)
        listing = ET.fromstring(phone.get(listing=True))
        names = {e.get('name'): e.get('size') for e in listing.findall('file')}
        if args.command == 'list-probes':
            print(json.dumps({n: s for n, s in names.items() if n.startswith('codex-')}, ensure_ascii=False))
            return
        if args.command == 'get-mic':
            if args.name not in names:
                raise ValueError('Test recording not found in phone memory / Sounds')
            started = time.monotonic()
            data = phone.get(args.name)
            report['transfer_seconds'] = time.monotonic() - started
            report.update(validate_amr(data))
            directory = ROOT / 'backups/audio'
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            output = directory / args.name
            if output.exists() and output.read_bytes() != data:
                raise ValueError('Local recording already exists with different bytes')
            output.write_bytes(data)
            output.chmod(0o600)
            report['local_file'] = str(output)
        else:
            if args.file.name in names:
                raise ValueError('Remote file already exists; choose a new probe name')
            data = args.file.read_bytes()
            print('Waiting for phone acceptance: ' + args.file.name, flush=True)
            started = time.monotonic()
            phone.put(args.file.name, data)
            report['transfer_seconds'] = time.monotonic() - started
            if phone.get(args.file.name) != data:
                raise ValueError('Uploaded reply readback differs')
            report['readback_verified'] = True
        report.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    (ROOT / 'reports' / ('usb-audio-' + args.command + '.json')).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
