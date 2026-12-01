"""Compare a bounded live bridge codec-cache sample with native audio traces.

This analyzes cached software state, not physical register readback or acoustic
success. No phone access or writes are performed.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTERS = (0xC0, 0xC2, 0xC5, 0xC6, 0xC9, 0xCC, 0xCE)


def analyze(report_path):
    report = json.loads(report_path.read_text())
    result = report['dsp_pause']
    packed = bytes.fromhex(result['codec_window_hex'])
    assert len(packed) == 8 and packed[7] & 128
    live = dict(zip(REGISTERS, packed[:7]))
    native_path = ROOT / 'reports/codec-state-trace-20261130T173623916319Z.json'
    native = json.loads(native_path.read_text())
    fields = json.loads((ROOT / 'research/w300-codec-fields.json').read_text())['fields']
    profiles = json.loads((ROOT / 'research/w300-cached-acoustic-profiles.json').read_text())['profiles']
    call = next(p for p in profiles if p['name'].endswith('/handset_0_call.apf'))
    apf = {f['name']: f['value'] for f in call['fields']}
    rows = []
    for field in fields:
        if field.get('api_register') not in live:
            continue
        mask, shift = field['mask'], field['shift']
        row = {'name': field['name'], 'register': hex(field['api_register']),
               'bridge': (live[field['api_register']] & mask) >> shift,
               'call_APF': apf[field['name']]}
        for phase in ('idle', 'recording', 'playback'):
            cache = bytes.fromhex(native['codec_' + phase + '_hex'])
            row[phase] = (cache[field['cache_value_offset']] & mask) >> shift
        rows.append(row)
    flags = packed[7]
    return {'source': str(report_path.relative_to(ROOT)),
            'native_source': str(native_path.relative_to(ROOT)),
            'codec_window_hex': packed.hex(), 'physical_register_readback': False,
            'duplex_audio_verified': False, 'fields': rows,
            'software_flags': {'power_override': flags & 3,
                               'flag17': bool(flags & 4), 'flag18': bool(flags & 8),
                               'flag19': bool(flags & 16), 'flag26': bool(flags & 32),
                               'exactly_one_AUC_path': bool(flags & 64)},
            'limitation': 'Seven cached registers sampled once inside the running bridge window. '
                          'Comparisons to native recording/playback are separate sessions. '
                          'POWER_ON override is not a physical power-status measurement.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    path = args.report.resolve()
    result = analyze(path)
    out = path.with_name(path.stem + '-codec-analysis.json')
    out.write_text(json.dumps(result, indent=2) + '\n')
    print(out)
    for row in result['fields']:
        print(row)
    print(result['software_flags'])
