"""One bounded DSP sample while the existing verified earpiece sample plays."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,validate_package
from build_dsp_play_read import ROOT,OUT,TAG,sha
from bt_capsule_host import VOICE_SHA
from audio_trace_host import rpc

def decode_result(row):
 sample=row[4:]
 valid=(row[0]==3 and row[2]==0 and sample[0]==0 and sample[2]==0 and sample[4]==1
        and sample[6]==0 and sample[8]==0 and sample[9]==0 and sample[15]==1
        and sample[24]==0x448fc949)
 return {'phase':row[0],'scheduled_ms':row[1],'error':row[2],
    'verified_live_play_handle':row[3],'fresh_sample_valid':valid,'worker_error':sample[2],
    'read_status':sample[16] if valid else None,'data':sample[19] if valid else None,
    'manager_byte':sample[20] if valid else None,
    'gate_before':(sample[21]&65535) if valid else None,
    'gate_after':(sample[21]>>16) if valid else None,'polls':sample[22] if valid else None,
    'callback_restored':sample[24]==0x448fc949}

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
 v=json.loads((OUT/'verification.json').read_text());blob=(OUT/'probe.ram').read_bytes()
 voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 assert v['passed'] and v['sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'status':'started','flash_writes':False,'DSP_program_writes':False,'microphone':False,
         'new_workers':False,'temporary_gate_bit':4,'snapshots':[]}
 path=ROOT/'reports'/('dsp-play-read-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 def save():path.write_text(json.dumps(report,indent=2)+'\n')
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s;save()
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==TAG
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   time.sleep(.35);raw=rpc(p,sid,b'\0');assert len(raw)==120
   row=struct.unpack('<30I',raw);report['snapshots'].append(row);save()
   if row[0] in (3,4):break
  else:raise TimeoutError('Playback probe status timed out; no retry')
  report['result']=decode_result(row)
  p.upload(sid,voice);report['final_state']=p.state();report['voice_restored_without_start']=True
  report['status']='completed' if row[0]==3 else 'probe_failed_no_retry';print(report['result'],flush=True)
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;save();print('Report:',path,flush=True)
if __name__=='__main__':main()
