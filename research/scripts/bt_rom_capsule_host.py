"""Read bounded controller ROM or fixed SRAM diagnostics; no flash or register writes."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
TAG=140
BLOCK=16
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA

def snapshot(p,sid,address=None):
 s=p.state()
 if not s or s['sid']!=sid or not s['open'] or s['tag']!=TAG or s['mode']!=2:
  raise RuntimeError('ROM probe screen changed; stopping')
 payload=b'\0' if address is None else b'\1'+struct.pack('<I',address)
 words=struct.unpack('>32H',payload.ljust(64,b'\0'))
 n=p.request(8,sid,len(payload),*words);r=p.command(9,sid,p.last_sequence)
 if n!=116 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad ROM reply')
 b=bytes.fromhex(r.split(',')[1])
 if len(b)!=116:raise RuntimeError('Bad ROM reply size')
 v=struct.unpack('<29I',b)
 return dict(zip(('phase','tag','error','length','outcome','ignored','busy','cancel'),v[:8]),
  data_hex=b[32:32+min(v[3],64)].hex(),address=v[24],native_diagnostic=v[25],pid=v[26],code=v[27],crc=v[28])
def wait(p,sid,outcome):
 for _ in range(40):
  time.sleep(.1);s=snapshot(p,sid)
  if s['error']:
   error=RuntimeError('Controller read error '+str(s['error'])+'; no retry');error.snapshot=s;raise error
  if not s['busy'] and not s['phase'] and s['outcome']==outcome:return s
 raise TimeoutError('Read remains pending in resident worker; no retry')
def main():
 global TAG,BLOCK
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
 ap.add_argument('--start',type=lambda s:int(s,0),required=True);ap.add_argument('--bytes',type=lambda s:int(s,0),required=True)
 ap.add_argument('--reader',type=int,choices=(2,3,4,5,6,7),default=3)
 a=ap.parse_args();TAG=202 if a.reader==7 else (144 if a.reader==6 else 137+a.reader);BLOCK=16 if a.reader==3 else 64
 OUT=ROOT/f'build/bt-rom-capsule-v{a.reader}'
 limit=0x47ffc if a.reader>=5 else (0x48000 if a.reader==4 else 0x42000)
 table=a.reader>=5 and 0x010004d8<=a.start and a.start+a.bytes<=0x01000630
 pcm=a.reader>=6 and a.bytes==64 and a.start in (0x01001040,0x01001080,0x0100516c)
 clock=a.reader==7 and a.bytes==64 and a.start in (0x01000a20,0x01000f40,0x0100549c)
 if a.start<0 or a.start%4 or a.bytes<BLOCK or a.bytes>4096 or a.bytes%BLOCK or (not (table or pcm or clock) and a.start+a.bytes>limit):
  ap.error(f'Aligned ROM start, {BLOCK}..4096 bytes in {BLOCK}-byte blocks, wholly below {hex(limit)} required')
 blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 verify=json.loads((OUT/'verification.json').read_text())
 assert verify['passed'] and verify['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'flash_writes':False,'register_writes':False,'audio':False,'PCM_changes':False,'SCO':False,'status':'started',
  'blocks':[],'launcher_sha256':sha(blob),'HCI_opcode':'0xfd10' if a.reader>=5 else '0xfd04','start':a.start,'bytes_requested':a.bytes,'reader':a.reader,'block_bytes':BLOCK}
 path=ROOT/'reports'/('bt-rom-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
 binary=path.with_suffix('.bin');serial=None;output=bytearray()
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==TAG
  report['ping']=wait(p,sid,2);print('Bounded ROM worker ready.',flush=True)
  for address in range(a.start,a.start+a.bytes,BLOCK):
   time.sleep(.1 if a.reader==3 else 0);snapshot(p,sid,address);v=wait(p,sid,1)
   if v['address']!=address or v['length']!=BLOCK or v['ignored'] or v['cancel']:
    raise RuntimeError('Unexpected ROM result; stopping without retry')
   output.extend(bytes.fromhex(v['data_hex']));report['blocks'].append(v)
   binary.write_bytes(output);report.update(bytes_read=len(output),sha256=sha(output),binary=str(binary))
   path.write_text(json.dumps(report,indent=2)+'\n')
   if len(output)%1024==0 or len(output)==a.bytes:print('Read',len(output),'of',a.bytes,'ROM bytes.',flush=True)
  p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True
  report['status']='completed'
 except BaseException as exc:
  report.update(status='failed',error=str(exc))
  if hasattr(exc,'snapshot'):report['error_snapshot']=exc.snapshot
  raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
