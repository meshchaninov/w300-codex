"""Read three fixed controller SRAM windows once; no MMIO, audio or writes.

Loads the separately verified RAM reader into an already open Codex screen.
Never follows a pointer automatically. Pending requests remain with the resident
worker; replacement is permitted only after its completion is confirmed.
"""
import argparse
import json
import struct
from datetime import datetime, timezone

import bt_rom_capsule_host as reader
from ram_loader_host import RamPhone, RamSerial, ROOT, validate_package
from bt_capsule_host import VOICE_SHA
from build_ram_loader import sha

WINDOWS=(0x01000a20,0x01000f40,0x0100549c)


def decode(blocks):
    data={b['address']:bytes.fromhex(b['data_hex']) for b in blocks}
    if set(data)!=set(WINDOWS) or len(blocks)!=3 or any(len(b)!=64 for b in data.values()):
        raise ValueError('Exactly three completed 64-byte clock windows required')
    return {
        'board_descriptor_pointer':hex(struct.unpack_from('<I',data[0x01000a20],0x14)[0]),
        'control_MMIO_pointer_not_dereferenced':hex(struct.unpack_from('<I',data[0x01000f40],0x1c)[0]),
        'clock_cache_valid':data[0x0100549c][0],
        'clock_cache_PCM_bit7':data[0x0100549c][1],
        'clock_cache_PCM_plus20_high_byte':data[0x0100549c][2],
        'physical_clock_frequency_verified':False,
        'duplex_audio_verified':False,
    }


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port',required=True)
    ap.add_argument('--board',action='store_true',help='Also read the exact board-table address observed on this handset')
    args=ap.parse_args()
    reader.TAG=203 if args.board else 202
    out=ROOT/('build/bt-rom-capsule-v8' if args.board else 'build/bt-rom-capsule-v7')
    blob=(out/'capsule.ram').read_bytes()
    voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
    verified=json.loads((out/'verification.json').read_text())
    if not verified['passed'] or verified['launcher_sha256']!=sha(blob) or sha(voice)!=VOICE_SHA:
        raise RuntimeError('Unverified reader or voice package')
    validate_package(blob);validate_package(voice)
    path=ROOT/'reports'/('bt-clock-snapshot-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    report={'status':'started','flash_writes':False,'controller_writes':False,
            'MMIO_reads':False,'audio':False,'blocks':[], 'launcher_sha256':sha(blob)}
    serial=None
    try:
        serial=RamSerial(args.port);p=RamPhone(serial);p.identify()
        s=p.state();report['initial_state']=s
        if not s or not s['open'] or s['mode'] not in (0,1):
            raise RuntimeError('Idle open RAM screen required')
        sid=s['sid'];p.upload(sid,blob)
        if p.request(5,sid)!=reader.TAG:raise RuntimeError('Wrong reader tag')
        report['ping']=reader.wait(p,sid,2)
        for address in WINDOWS:
            reader.snapshot(p,sid,address)
            value=reader.wait(p,sid,1)
            if value['address']!=address or value['length']!=64 or value['ignored'] or value['cancel']:
                raise RuntimeError('Unexpected clock snapshot; no retry')
            report['blocks'].append(value)
            path.write_text(json.dumps(report,indent=2)+'\n')
        report['decoded']=decode(report['blocks'])
        if args.board:
            if report['decoded']['board_descriptor_pointer']!='0x1009284':
                raise RuntimeError('Board pointer changed; refusing board-table read')
            reader.snapshot(p,sid,0x01009284)
            value=reader.wait(p,sid,1)
            if value['address']!=0x01009284 or value['length']!=64 or value['ignored'] or value['cancel']:
                raise RuntimeError('Unexpected board result; no retry')
            report['board_block']=value
            b=bytes.fromhex(value['data_hex'])
            report['decoded'].update(board_kind=b[0x26],clock_selector=b[0x27]&15,
                                     board_PCM_bit15_capability=bool(b[0x27]&16),
                                     board_byte27=b[0x27])
        p.upload(sid,voice);report['final_state']=p.state()
        report['voice_restored_without_start']=True
        report['status']='completed'
        print(json.dumps(report['decoded'],indent=2),flush=True)
    except BaseException as exc:
        report.update(status='failed',error=str(exc))
        if hasattr(exc,'snapshot'):report['error_snapshot']=exc.snapshot
        raise
    finally:
        if serial:serial.close()
        report['USB_released']=True
        path.write_text(json.dumps(report,indent=2)+'\n')
        print('Report:',path,flush=True)


if __name__=='__main__':main()
