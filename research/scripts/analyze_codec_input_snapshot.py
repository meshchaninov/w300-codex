"""Compare captured native input configuration, without guessing codec bit meanings."""
import argparse,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
NATIVE=ROOT/'reports/codec-state-trace-20261130T173623916319Z.json'
def analyze(path):
    report=json.loads(path.read_text());native=json.loads(NATIVE.read_text())
    active=report['codec_active'];cache=bytes.fromhex(active['cache_hex'])
    recorded=bytes.fromhex(native['codec_recording_hex'])
    current=bytes.fromhex(active['software_state_hex'])
    control=bytes.fromhex(native['control_recording']['software_state_hex'])
    assert len(cache)==len(recorded)==768 and len(current)==len(control)==64
    fields=json.loads((ROOT/'research/w300-codec-fields.json').read_text())['fields']
    differences=[]
    for field in fields:
        if 'api_register' not in field:continue
        off,mask,shift=(field[k] for k in ('cache_value_offset','mask','shift'))
        live,reference=((v[off]&mask)>>shift for v in (cache,recorded))
        if live!=reference:differences.append(dict(index=field['index'],name=field['name'],register=hex(field['api_register']),live=live,native_recording=reference))
    return dict(source=str(path.relative_to(ROOT)),native_source=str(NATIVE.relative_to(ROOT)),
      physical_register_readback=False,stable_full_two_reads=active['stable_two_reads'],
      registers={hex(r):dict(live=cache[3*((r+0x78)&255)+1],native_recording=recorded[3*((r+0x78)&255)+1]) for r in range(0xc0,0xd1)},
      decoded_field_differences=differences,
      control_byte_differences=[dict(offset=i,live=a,native_recording=b) for i,(a,b) in enumerate(zip(current[:30],control[:30])) if a!=b],
      limitation='Separate sessions; current values are RAM cache, not physical ADC proof. No automatic register changes are justified by this comparison alone.')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('report',type=Path);a=ap.parse_args()
    p=a.report.resolve();result=analyze(p);out=p.with_name(p.stem+'-input-analysis.json')
    out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));print(out)
