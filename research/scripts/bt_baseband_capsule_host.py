"""One bounded read of controller revision and cached PCM; no routing changes."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from build_bt_baseband_capsule import OUT
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA

def snapshot(p,sid,command=0):
 s=p.state()
 if not s or s['sid']!=sid or not s['open'] or s['tag']!=115 or s['mode']!=2:
  raise RuntimeError('Radio probe screen changed; stopping')
 n=p.request(8,sid,1,command<<8,*([0]*31));r=p.command(9,sid,p.last_sequence)
 if n!=116 or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad radio probe reply')
 b=bytes.fromhex(r.split(',')[1])
 if len(b)!=116:raise RuntimeError('Bad radio probe size')
 v=struct.unpack('<29I',b)
 return dict(zip(('phase','tag','error','length','outcome','ignored','busy','cancel'),v[:8]),
  revision_hex=b[32:32+min(v[3],64)].hex(),cached_pcm_hex=b[96:101].hex(),pid=v[26],code=v[27],crc=v[28])
def wait(p,sid,outcome,report):
 for _ in range(20):
  time.sleep(.25);s=snapshot(p,sid);report.append(s)
  if s['error']:raise RuntimeError('Controller read failed; no retry')
  if not s['busy'] and not s['phase'] and s['outcome']==outcome:return s
 raise TimeoutError('Read still pending; worker remains resident, no retry')
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
 blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 verify=json.loads((OUT/'verification.json').read_text())
 assert verify['passed'] and verify['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'flash_writes':False,'audio':False,'PCM_changes':False,'SCO':False,'status':'started','snapshots':[],
  'launcher_sha256':sha(blob),'native_request':'BASEBANDINFO_GET'}
 path=ROOT/'reports'/('bt-baseband-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==115
  report['ping']=wait(p,sid,2,report['snapshots']);print('Read-only worker ready.',flush=True)
  report['start']=snapshot(p,sid,1);report['result']=wait(p,sid,1,report['snapshots'])
  b=bytes.fromhex(report['result']['revision_hex'])
  report['model_info']={'valid_fields':b[0],'HCI_version':b[2],'HCI_revision':int.from_bytes(b[4:6],'little'),
   'LMP_version':b[6],'LMP_subversion':int.from_bytes(b[8:10],'little'),'manufacturer_id':int.from_bytes(b[10:12],'little')}
  print('Controller model info:',report['model_info'],flush=True)
  p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True
  report['status']='completed'
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
