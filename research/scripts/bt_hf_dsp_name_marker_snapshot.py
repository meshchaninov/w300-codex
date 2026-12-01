"""One changed diagnostic-name write, observed and restored under paused PCM; status queries never retrigger it."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=169
def run(p,sid,log,sleep=time.sleep):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise RuntimeError('DSP PCM probe already active')
 if previous['samples'][7] or previous['marker_writes'] or previous['marker_state']:raise RuntimeError('DSP PCM probe already used this boot')
 log.append(snapshot(p,sid,18,expected_tag=TAG))
 for _ in range(80):
  sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('DSP PCM probe refused; no retry')
  if s['tag']!=previous['tag'] and not s['busy'] and not s['phase'] and s['outcome']==1:
   v=s['samples']
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,6,0x68b5b0d8,0,0x10001] or not 703<=v[6]<=8192 or
       v[7]!=4 or s['marker_writes']!=2 or s['marker_state']!=4 or s['marker_offset']!=12 or (v[5]&65535)!=v[5]>>16):
    raise RuntimeError('DSP PCM pause/resume not verified; no repeat: '+str(v))
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
     'both_stopped_flags':v[3],'code_word_FNV':v[2],'stable_counter_bytes':64,'counter_interval_ms':40,
     'restored_local_flags':v[4],'commands_sent':v[7],'polls':v[6],
     'gate_before':v[5]&65535,'gate_after':v[5]>>16,
     'marker_writes':s['marker_writes'],'marker_state':s['marker_state'],'marker_offset':s['marker_offset'],
     'changed_name_observed_and_restored':True,'target_DSP_word':0xb1c4,'recipe_restored':True,'DSP_code_written':False,'full_PCM_quiescence_proven':False}
 raise TimeoutError('DSP PCM probe result pending; do not reissue')
