"""Inspect a ROM reader once, restore voice only after pending work is drained."""
import json,struct,argparse
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT
from bt_capsule_host import VOICE_SHA
from build_ram_loader import sha

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
 path=ROOT/'reports'/('bt-rom-recovery-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
 r={};serial=RamSerial(a.port)
 try:
  p=RamPhone(serial);p.identify();s=p.state();r['initial']=s
  if not s or not s['open'] or s['mode']!=2 or s['tag'] not in (138,139,140,141,142,143,144,145,202,203):raise RuntimeError('Expected active known ROM reader')
  sid=s['sid'];n=p.request(8,sid,1,*([0]*32));raw=p.command(9,sid,p.last_sequence)
  if n!=116 or not raw.startswith('+ERAM:D,'):raise RuntimeError('Bad snapshot')
  b=bytes.fromhex(raw.split(',')[1]);v=struct.unpack('<29I',b)
  r['snapshot_words']=v;r['partial_data_hex']=b[32:32+min(v[3],64)].hex();print('phase,error,length,busy:',v[0],v[2],v[3],v[6],flush=True)
  if v[0] or v[6]:raise RuntimeError('Native operation pending; no module replacement')
  voice=(ROOT/'build/ram-loader/voice.ram').read_bytes();assert sha(voice)==VOICE_SHA
  p.upload(sid,voice);r['final']=p.state();r['restored_without_start']=True
 finally:
  serial.close();r['USB_released']=True;path.write_text(json.dumps(r,indent=2)+'\n');print(path,flush=True)
if __name__=='__main__':main()
