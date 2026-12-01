"""Validate the bounded live PCM snapshots; no handset access or writes."""
from pathlib import Path
import hashlib,json,struct
ROOT=Path(__file__).resolve().parents[1]
REPORTS=('coreaudio-sco-20261130T123657000471Z.json','coreaudio-sco-20261130T123758140962Z.json')
def main():
 blocks={};evidence=[];out=ROOT/'build/dsp-live';out.mkdir(exist_ok=True)
 for name in REPORTS:
  p=json.loads((ROOT/'reports'/name).read_text())
  assert p['local_audio_final']['phase']==0 and not p['local_audio_final']['error']
  for b in p['dsp_blocks']:
   assert b['SCO_open_after_capture'] and b['gate_before']==b['gate_after'] and 0<b['polls']<=8192
   raw=bytes.fromhex(b['raw_little_endian_hex']);assert len(raw)==b['pairs']*4
   assert hashlib.sha256(raw).hexdigest()==b['sha256']
   blocks[b['index']]=(b,raw)
   target=out/f'base-region{b["index"]}-{name[14:-5]}.bin';target.write_bytes(raw)
   evidence.append({'report':name,'region':b['index'],'path':str(target.relative_to(ROOT)),
                    'bytes':len(raw),'sha256':b['sha256'],'polls':b['polls']})
 source=(ROOT/'build/dsp-images/443e66cc.bin').read_bytes()
 valid=(ROOT/'build/dsp-images/443e66cc.valid').read_bytes()
 assert set(blocks)=={1,2,3,4}
 meta,handler=blocks[1];assert meta['start_word']==0x80 and all(valid[0x100:0x400]) and handler==source[0x100:0x400]
 def word(address):
  for b,raw in blocks.values():
   offset=2*(address-b['start_word'])
   if 0<=offset<len(raw)-1:return struct.unpack_from('<H',raw,offset)[0]
  raise ValueError(hex(address))
 config=[word(a) for a in range(0x2e2c,0x2e42)]
 expected=[0x800,0x200,0,0,0,0,0x3010,0x1010,0,0,0,0,0xcb2,0xcb2,0,0,1,0x1e,0x32,0,0,8000]
 assert config==expected
 flags={name:word(a) for name,a in [('BT_RX',0x2e42),('BT_TX',0x2e43),('local_RX',0x2e44),('local_TX',0x2e45)]}
 assert flags==dict(BT_RX=0,BT_TX=0,local_RX=1,local_TX=1)
 assert word(0xb10c)==0 and word(0xb10d)==0x100
 result={'hardware_readback':True,'DSP_program_writes':False,'DSP_config_writes':False,
   'evidence':evidence,'complete_PCM_handler_matches_original':True,
   'verified_code_byte_range':['0x100','0x400'],'range_end_exclusive':True,
   'actual_handler_end_byte_exclusive':'0x3d6','config_words_including_opcode':config,
   'software_channel_enable_flags':flags,'sample_rate':8000,'bank_selector':word(0x2e30),
   'RX_frame_words':word(0x2b73),'TX_frame_words':word(0x2b71),
   'RX_current_pointer':(word(0x2b80)<<16)|word(0x2b81),
   'TX_current_pointer':(word(0x2b84)<<16)|word(0x2b85),
   'descriptor_handler_byte_pointer':(word(0xb10c)<<16)|word(0xb10d),
   'limits':['Register configuration cache/enable flags are DSP RAM, not direct peripheral IO-register readback.',
             'Live data regions are sequential snapshots, not a single simultaneous snapshot.',
             'No useful microphone/earpiece SCO bridge verified.'],
   'next':'Validate native DSP writer44ce2734 ABI and a bounded same-value transaction before any routing patch. Preserve program/config originals and disable/quiesce relevant IRQ paths before executable-code changes.'}
 target=ROOT/'research/w300-dsp-block-capture.json';target.write_text(json.dumps(result,indent=2)+'\n')
 print('Full768-byte PCM code matches. LocalRX/TX flags1; BTRX/TX flags0; rate8000.',target)
if __name__=='__main__':main()
