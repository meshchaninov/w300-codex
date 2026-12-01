"""Index acquired ROM blocks; holes remain explicit, not trusted bytes."""
import json,struct,hashlib,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def collect():
 data=bytearray(b'\xff'*0x48000);mask=bytearray(len(data));sources=[]
 for p in sorted((ROOT/'reports').glob('bt-rom-*.json')):
  j=json.loads(p.read_text())
  if not isinstance(j.get('blocks'),list):continue
  for b in j['blocks']:
   if b.get('error') or b.get('length') not in (16,64) or b.get('phase') or b.get('busy'):continue
   raw=bytes.fromhex(b['data_hex']);start=b['address']
   if start>=0x01000000:continue # Fixed handler-table snapshots are RAM, not ROM.
   assert len(raw) in (16,64) and 0<=start<=len(data)-len(raw)
   for i,v in enumerate(raw,start):
    if mask[i] and data[i]!=v:raise ValueError(f'ROM changed at {i:x}: {p}')
    data[i]=v;mask[i]=1
  sources.append(str(p.relative_to(ROOT)))
 ranges=[];i=0
 while i<len(mask):
  if not mask[i]:i+=1;continue
  start=i
  while i<len(mask) and mask[i]:i+=1
  ranges.append((start,i))
 return data,mask,ranges,sources
def main():
 data,mask,ranges,sources=collect();out=ROOT/'build/bt-controller-rom';out.mkdir(exist_ok=True)
 (out/'sparse.bin').write_bytes(data);(out/'valid.bin').write_bytes(mask)
 j={'bytes_acquired':sum(mask),'ranges':[[hex(a),hex(b)] for a,b in ranges],'holes_are_not_rom':True,'sources':sources,'strings':[],'opcode_literals':{}}
 for a,b in ranges:
  for m in re.finditer(rb'[\x20-\x7e]{8,}',data[a:b]):j['strings'].append({'address':hex(a+m.start()),'text':m.group().decode()})
 for op in (0xfc07,0xfc28,0xfc29,0xfd04,0xfd06,0xfd10):
  pat=struct.pack('<H',op)
  j['opcode_literals'][hex(op)]=[hex(i) for a,b in ranges for i in range(a,b-1,2) if data[i:i+2]==pat]
 (out/'index.json').write_text(json.dumps(j,indent=2)+'\n')
 print(json.dumps({k:v for k,v in j.items() if k!='sources'},indent=2))
if __name__=='__main__':main()
