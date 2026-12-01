"""Read DSP identity during a bounded native recording; no audio download."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,validate_package
from build_dsp_record_read import ROOT,OUT,TAG,sha
from bt_capsule_host import VOICE_SHA
from audio_trace_host import rpc
TARGETS=(0x80,0xaf16,0xb10c,0x9e4f)
def decode_sample(row,index):
 s=row[4:]
 if (len(row)!=30 or row[0]!=index or row[1]!=TARGETS[index-1] or
     s[0] or s[2] or s[4]!=1 or s[6] or s[8] or s[9] or s[11]!=1 or
     s[14]!=s[25] or not s[15] or s[16] or s[23]!=row[1] or
     s[24]!=0x448fc949 or (s[21]&65535)!=(s[21]>>16)):
  raise RuntimeError('DSP sample provenance/read/cleanup invalid')
 return dict(index=index,requested_word=row[1],worker_pid=row[2],worker_crc=row[3],
             generation_tag=s[1],data=s[19],manager_byte=s[20],gate_before=s[21]&65535,
             gate_after=s[21]>>16,polls=s[22],callback_restored=True)
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
 v=json.loads((OUT/'verification.json').read_text());blob=(OUT/'probe.ram').read_bytes()
 voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 assert v['passed'] and v['sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'status':'started','flash_writes':False,'DSP_program_writes':False,'microphone':True,
         'new_workers':False,'temporary_gate_bit':4,'audio_downloaded':False,'snapshots':[]}
 path=ROOT/'reports'/('dsp-record-read-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
 serial=None
 def save():path.write_text(json.dumps(report,indent=2)+'\n')
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s;save()
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==TAG
  print('Bounded recorder/DSP probe started',flush=True)
  deadline=time.monotonic()+18
  while time.monotonic()<deadline:
   time.sleep(.35);raw=rpc(p,sid,b'\0');assert len(raw)==32
   row=struct.unpack('<8I',raw);report['snapshots'].append(row);save()
   if row[0] in (4,5):break
  else:raise TimeoutError('Recorder or DSP cleanup pending; module retained, no forced replacement')
  report['result']=dict(zip(('phase','scheduled_ms','error','sample_count','pending','native_recorder_phase','file_size','file_crc'),row))
  report['samples']=[]
  for index in range(1,row[3]+1):
   raw=rpc(p,sid,bytes([index]));assert len(raw)==120
   sample=decode_sample(struct.unpack('<30I',raw),index);report['samples'].append(sample)
   print('DSP word %04x = %08x'%(sample['requested_word'],sample['data']),flush=True)
  assert len({x['generation_tag'] for x in report['samples']})==len(report['samples'])
  if row[0]==4:assert not row[2] and row[3]==4 and not row[4] and row[5]==3 and row[6]>=100
  p.upload(sid,voice);report['final_state']=p.state();report['voice_restored_without_start']=True
  report['status']='completed' if row[0]==4 else 'probe_failed_no_retry';print(report['result'],flush=True)
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;save();print('Report:',path,flush=True)
if __name__=='__main__':main()
