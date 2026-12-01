"""One DSP6 sample via the HFP bridge; reject failures and stale samples."""
import time
from auc_dispatch_capsule_host import snapshot
TARGETS=(0x80,0xaf16,0xb10c,0x9e4f,0x1422,0x130e,0x2e30,0x2b80,0x2b84)
def read(p,sid,log,index=1):
 if not 1<=index<=len(TARGETS):raise ValueError('Fixed DSP index required')
 previous=snapshot(p,sid,19,expected_tag=158);log.append(previous)
 if previous['busy'] or previous['active']:raise RuntimeError('DSP reader already active')
 first=snapshot(p,sid,18 if index==1 else 18+index,expected_tag=158);log.append(first)
 for _ in range(16):
  time.sleep(.1);s=snapshot(p,sid,19,expected_tag=158);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('DSP reader refused/failed; no retry')
  if not s['busy'] and not s['phase'] and s['outcome']==1 and s['tag']!=previous['tag']:
   if not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949:
    raise RuntimeError('DSP sample/cleanup not verified')
   v=s['samples']
   if v[7]!=TARGETS[index-1] or s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid']:
    raise RuntimeError('DSP sample address/callback mismatch')
   if v[0] or (v[5]&65535)!=v[5]>>16:raise RuntimeError('DSP read/gate restore failed')
   return {'data':v[3],'address':v[7],'manager_byte':v[4],'gate_before':v[5]&65535,
           'gate_after':v[5]>>16,'polls':v[6],'worker_pid':s['pid']}
 raise TimeoutError('DSP read pending; do not reissue')
