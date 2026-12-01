"""Trigger exactly once; validate full completion of fixed same-value probe."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=163
def run(p,sid,log):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise RuntimeError('DSP probe already active')
 if previous['samples'][7]:raise RuntimeError('DSP same-value write already issued this boot; no repeat')
 log.append(snapshot(p,sid,18,expected_tag=TAG))
 for _ in range(16):
  time.sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('DSP probe refused/failed; no retry')
  if s['tag']!=previous['tag'] and not s['busy'] and not s['phase'] and s['outcome']==1:
   v=s['samples']
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,6,0,0x08000200,0x08000200] or not 34<=v[6]<=8192 or
       v[7]!=1 or (v[5]&65535)!=v[5]>>16):
    raise RuntimeError('DSP same-value transaction not verified; no repeat: '+str(v))
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],'writer_register_word':0x2e2d,
     'readback_word':0x2e2c,'before':v[3],'after':v[4],'write_commands':v[7],
     'polls':v[6],'gate_before':v[5]&65535,'gate_after':v[5]>>16,
     'recipe_and_neighbors_match':True,'hardware_write_completed':True,
     'routing_changed':False,'DSP_code_written':False}
 raise TimeoutError('DSP same-value result pending; do not reissue')
