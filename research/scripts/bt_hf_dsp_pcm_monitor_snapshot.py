"""One explicit temporary executable monitor, with authoritative rollback check."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=171
class MonitorFailure(RuntimeError):
 def __init__(self,message,unconfirmed=True):
  super().__init__(message);self.program_unconfirmed=unconfirmed
def run(p,sid,log,sleep=time.sleep):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise MonitorFailure('PCM monitor already active')
 if previous['samples'][7]:raise MonitorFailure('PCM monitor already used',False)
 try:
  log.append(snapshot(p,sid,18,expected_tag=TAG))
  for _ in range(160):
   sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
   if s['error'] or s['hook_error']:raise MonitorFailure('PCM monitor callback state not confirmed')
   if s['tag']==previous['tag'] or s['busy'] or s['phase'] or s['outcome']!=1:continue
   v=s['samples'];restored=v[1]==12 and v[2]==0x68b5b0d8 and v[4]==0x10001
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,12,0x68b5b0d8,1,0x10001] or not 887<=v[6]<=8192 or
       v[7]!=((8<<16)|32) or (v[5]&65535)!=v[5]>>16):
    raise MonitorFailure('PCM execution/rollback not verified: '+str(v),not restored)
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
    'monitor_executed':True,'original_code_restored':True,'original_code_FNV':v[2],
    'restored_local_flags':v[4],'port_commands':v[7]>>16,'code_write_commands':v[7]&65535,
    'polls':v[6],'gate_before':v[5]&65535,'gate_after':v[5]>>16,
    'IO_4000_control':s['monitor_control'],'IO_4003_status':s['monitor_status'],
    'IO_4005_mask':s['monitor_mask'],'DSP_code_temporarily_written':True,
    'PCM_configuration_changed':False,'duplex_audio_verified':False}
  raise MonitorFailure('PCM monitor completion pending; do not retrigger')
 except MonitorFailure:raise
 except Exception as exc:raise MonitorFailure('PCM monitor transport failed; program state unconfirmed: '+str(exc)) from exc
