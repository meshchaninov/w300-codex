"""Compare fixed live DSP samples with extracted ROM images; no hardware IO.

A descriptor or a short byte match does not prove a complete image or that a
handler was executed. Odd requested word 0x9e4f returned the preceding aligned
pair; record that observation explicitly instead of silently shifting data.
"""
from pathlib import Path
import json,struct
ROOT=Path(__file__).resolve().parents[1]
REPORTS=('coreaudio-sco-20261130T120123108628Z.json',
         'coreaudio-sco-20261130T120339120600Z.json',
         'coreaudio-sco-20261130T120438769207Z.json')
def main():
 images={}
 for stem in ('443e66cc','445a9a10'):
  base=ROOT/'build/dsp-images'/stem
  images[stem]=(base.with_suffix('.bin').read_bytes(),base.with_suffix('.valid').read_bytes())
 samples=[];excluded=[];rows=[]
 for name in REPORTS:
  report=json.loads((ROOT/'reports'/name).read_text())
  assert report['local_audio_final']['phase']==0 and not report['local_audio_final']['error']
  for sample in report['dsp_sco_local_audio']:
   row={'report':name,**sample}
   assert row['gate_before']==row['gate_after'] and row['polls']<2048
   if not sample['SCO_open_after']:
    row['reason']='SCO closed by post-read check; not evidence of overlapping active SCO'
    excluded.append(row);continue
   row['matches']=[];word=sample['address']
   for stem,(raw,valid) in images.items():
    for candidate in sorted({word,word&~1}):
     offset=candidate*2
     if offset+4<=len(raw) and all(valid[offset:offset+4]):
      hi,lo=struct.unpack_from('<HH',raw,offset)
      if (hi<<16|lo)==sample['data']:
       row['matches'].append({'image':stem,'word':candidate,'exact_requested_word':candidate==word})
   samples.append(row)
  audio=[json.loads(line) for line in report['audio_output'].splitlines() if line.startswith('{')]
  finished=next(x for x in audio if x.get('event')=='finished')
  assert finished['defaults_unchanged'] and finished['invalid_buffers']==0 and not finished['input_saved']
  rows.append({'report':name,'captured_samples':finished['captured_samples'],
               'generated_samples':finished['generated_samples'],
               'nonzero_samples':sum(x['nonzero'] for x in finished['windows']),
               'useful_microphone_audio_verified':False})
 values={s['address']:s['data'] for s in samples}
 assert values[0xaf16]==0x13c9e and values[0xb10c]==0xbb80
 assert values[0x9e4f]==0x4804a031 and values[0x1422]==0 and values[0x130e]==0x12b7
 assert all(values[x]==0x20972097 for x in (0x2e30,0x2b80,0x2b84))
 result={'hardware_readback':True,'DSP_program_writes':False,'DSP_config_writes':False,
  'samples':samples,'excluded_overlap_samples':excluded,'audio_measurements':rows,
  'finding':'Live descriptor af16 points to byte13c9e and alternate descriptor b10c is bb80, both matching image445a9a10. Handler-adjacent word pair also matches this image. Global1422 selects local bank; TX pointer130e is12b7.',
  'odd_address_observation':'Request9e4f returned4804a031, matching image4 at9e4e, not at9e4f. Consistent with an aligned32-bit debug window; alignment semantics are not independently proven.',
  'limits':['Short matches do not verify the entire handler/image or prove IRQ execution.',
            'Base-image globals contain20972097; do not treat them as live pointers.',
            'No useful duplex Bluetooth audio established.'],
  'next':'Determine how recorder/voice mode selects a DSP image with both RX and TX before designing a DSP-side bridge.'}
 out=ROOT/'research/w300-dsp-live-pcm.json';out.write_text(json.dumps(result,indent=2)+'\n')
 print('Validated',len(samples),'live-overlap samples;',len(excluded),'excluded;',out)
if __name__=='__main__':main()
