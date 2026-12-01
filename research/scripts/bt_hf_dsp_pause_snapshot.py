"""One explicit guarded source stop/resume; status queries never retrigger it."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=165
def run(p,sid,log,sleep=time.sleep):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise RuntimeError('DSP source probe already active')
 if previous['samples'][7]:raise RuntimeError('DSP source probe already used this boot')
 log.append(snapshot(p,sid,18,expected_tag=TAG))
 for _ in range(80):
  sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('DSP source probe refused; no retry')
  if s['tag']!=previous['tag'] and not s['busy'] and not s['phase'] and s['outcome']==1:
   v=s['samples']
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,6,0,1,0x10001] or not 32<=v[6]<=8192 or
       v[7]!=2 or (v[5]&65535)!=v[5]>>16):
    raise RuntimeError('DSP source stop/resume not verified; no repeat: '+str(v))
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
     'source_stopped_flag':v[3]>>16,'sink_kept_running_flag':v[3]&65535,
     'restored_local_flags':v[4],'commands_sent':v[7],'polls':v[6],
     'gate_before':v[5]&65535,'gate_after':v[5]>>16,
     'recipe_restored':True,'DSP_code_written':False,'full_PCM_quiescence_proven':False}
 raise TimeoutError('DSP source probe result pending; do not reissue')
