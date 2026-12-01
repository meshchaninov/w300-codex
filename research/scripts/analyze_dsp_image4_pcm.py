"""Inspect the PCM descriptor in image4, whose first word pair matched live RAM.

The four-byte match does not identify every currently loaded DSP section.
Do not use this static descriptor as a live patch address without readback.
"""
import hashlib,json,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 directory=ROOT/'build/dsp-images';raw=(directory/'445a9a10.bin').read_bytes();valid=(directory/'445a9a10.valid').read_bytes()
 index=json.loads((directory/'index.json').read_text())
 row=next(x for x in index['images'] if x['MAIN_start']==0x445a9a10)
 assert hashlib.sha256(raw).hexdigest()==row['sha256']
 code=bytearray(raw);code[0::2],code[1::2]=code[1::2],code[0::2]
 def check(address,expected):
  b=bytes.fromhex(expected);assert all(valid[address:address+len(b)])
  assert bytes(code[address:address+len(b)])==b,hex(address)
 assert all(valid[0xaf13*2:0xaf18*2])
 assert struct.unpack_from('<H',raw,0xaf13*2)[0]==0xafa8
 assert struct.unpack_from('<HH',raw,0xaf16*2)==(1,0x3c9e)
 name='Pcmif_InterruptFunc\0'.encode('utf-16le')
 assert all(valid[0xafa8*2:0xafa8*2+len(name)])
 assert raw[0xafa8*2:0xafa8*2+len(name)]==name
 check(0x13cb7,'a931001422')
 check(0x13ce5,'ed31bf00130e')
 check(0x13cf3,'764017b8c9619a')
 check(0x13d33,'764018b8c9619a')
 check(0x13d5d,'764016b8c9619a')
 check(0x13d69,'764003b8')
 check(0x13d87,'fb61ffff9a')
 check(0x13d9f,'4804')
 body=bytes(code[0x13c9e:0x13da1]);assert all(valid[0x13c9e:0x13da1])
 assert bytes.fromhex('76401ab8') not in body and bytes.fromhex('76401bb8') not in body
 report={'hardware_executed':False,'DSP_emulation':False,'image_sha256':row['sha256'],
  'descriptor_DSP_word':'0xaf16','entry_DSP_byte':'0x13c9e','name_DSP_word':'0xafa8',
  'name':'Pcmif_InterruptFunc','bank_selector_DSP_word':'0x1422','TX_buffer_pointer_DSP_word':'0x130e',
  'local_TX_FIFO':'0x4017','stereo_second_TX_FIFO':'0x4018','BT_recipe_TX_FIFO':'0x4016',
  'ack_IO':'0x4003','ack_value':'0xffff','RX_FIFO_reference_found_in_this_handler':False,
  'scope':'This handler performs TX transfers. This does not prove all input paths in image4 are absent.',
  'live_readback_required':['descriptor0xaf16','handler0x13c9e','global0x1422','alternate base-image descriptor0xb10c'],
  'warning':'One live word pair at0x80 is consistent with image4; current descriptor/handler ownership is not verified.'}
 (ROOT/'research/w300-dsp-image4-pcm.json').write_text(json.dumps(report,indent=2)+'\n')
 print('Checked image4 PCM descriptor and TX FIFO instructions; live descriptor still unverified.')
if __name__=='__main__':main()
