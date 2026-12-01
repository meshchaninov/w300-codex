"""Default to a worker-only ping; --read explicitly enables one bounded DSP read."""
import argparse,json,time,struct
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from auc_dispatch_capsule_host import snapshot
from build_dsp_read_capsule import OUT,TAG
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
 ap.add_argument('--read',action='store_true',help='After ping, issue one fixed DSP read; omitted means no DSP access')
 a=ap.parse_args()
 blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 verification=json.loads((OUT/'verification.json').read_text())
 assert verification['passed'] and verification['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'status':'started','DSP_program_writes':False,'DSP_config_writes':False,'clock_writes':a.read,'flash_writes':False,
         'temporary_gate_bit':{'address':'0xf9090014','mask':4,'restored':None} if a.read else None,
         'explicit_read_requested':a.read,'read_window_command':2 if a.read else None,'fixed_DSP_word_address':128 if a.read else None,
         'poll_bound':2048 if a.read else 0,'snapshots':[],'launcher_sha256':sha(blob)}
 path=ROOT/'reports'/('dsp-read-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 def save():path.write_text(json.dumps(report,indent=2)+'\n')
 def wait(p,sid,outcome):
  for _ in range(20):
   time.sleep(.25);s=snapshot(p,sid,expected_tag=TAG);report['snapshots'].append(s)
   if s['error'] or s['hook_error']:raise RuntimeError('AUC observer error; no retry')
   if not s['busy'] and not s['phase'] and s['outcome']==outcome:return s
  raise TimeoutError('AUC response pending; resident worker retained')
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s;save()
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==TAG
  report['ping']=wait(p,sid,2);save()
  if not a.read:
   p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True
   report['status']='ping_only_completed';print('Worker ping completed; no DSP read requested.',flush=True);return
  print('DSP read worker ready; one fixed read',flush=True)
  report['start']=snapshot(p,sid,1,expected_tag=TAG);result=wait(p,sid,1);report['result']=result;save()
  assert not result['active'] and result['callback_pointer']==0x448fc949
  assert result['auc_calls']==1 and result['sampled']==1 and result['callback_pid']==result['auc_pid']
  values=result['samples'];report['DSP_read']=dict(zip(('status','control_before','control_after','data','manager_byte','gate_before_after','polls','requested_address'),values))
  report['temporary_gate_bit']['restored']=(values[5]&65535)==values[5]>>16
  assert report['temporary_gate_bit']['restored'], 'Gate changed; stop further requests'
  report['matching_extracted_samples']=[]
  if values[0]==0:
   index=json.loads((ROOT/'build/dsp-images/index.json').read_text())
   for row in index['images']:
    stem=f"{row['MAIN_start']:08x}";raw=(ROOT/'build/dsp-images'/(stem+'.bin')).read_bytes();valid=(ROOT/'build/dsp-images'/(stem+'.valid')).read_bytes()
    for word in (127,128,129):
     if len(raw)>=word*2+4 and all(valid[word*2:word*2+4]):
      hi,lo=struct.unpack_from('<HH',raw,word*2)
      if hi<<16|lo==values[3]:report['matching_extracted_samples'].append({'image':stem,'first_DSP_word':word})
  p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True
  report['status']='completed' if values[0]==0 else 'read_unavailable_no_retry'
  print(report['DSP_read'],flush=True);print('Matches:',report['matching_extracted_samples'],flush=True)
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;save();print('Report:',path,flush=True)
if __name__=='__main__':main()
