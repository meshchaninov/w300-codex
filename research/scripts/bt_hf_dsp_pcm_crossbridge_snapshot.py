"""One explicit temporary executable monitor, with authoritative rollback check."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=183
class MonitorFailure(RuntimeError):
 def __init__(self,message,unconfirmed=True):
  super().__init__(message);self.program_unconfirmed=unconfirmed
def run(p,sid,log,sleep=time.sleep):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise MonitorFailure('PCM codec/BT crossbridge already active')
 if previous['samples'][7]:raise MonitorFailure('PCM codec/BT crossbridge already used',False)
 try:
  log.append(snapshot(p,sid,18,expected_tag=TAG))
  for _ in range(160):
   sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
   if s['error'] or s['hook_error']:raise MonitorFailure('PCM codec/BT crossbridge callback state not confirmed')
   if s['tag']==previous['tag'] or s['busy'] or s['phase'] or s['outcome']!=1:continue
   v=s['samples'];restored=v[1]==12 and v[2]==0x68b5b0d8 and v[4]==0x10001
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,12,0x68b5b0d8,3,0x10001] or not 1203<=v[6]<=8192 or
       v[7]!=((12<<16)|149) or s['slot_config7']!=0x3000 or s['slot_config8']!=0x1010 or (v[5]&65535)!=v[5]>>16):
    raise MonitorFailure('PCM execution/rollback not verified: '+str(v),not restored)
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
    'crossbridge_probe_completed':True,'microphone_earpiece_verified':False,'physical_slot_config_restored':True,'original_code_restored':True,'original_code_FNV':v[2],
    'restored_local_flags':v[4],'port_commands':v[7]>>16,'DSP_window_write_commands':v[7]&65535,'code_pair_write_commands':148,'mode_write_commands':1,
    'polls':v[6],'gate_before':v[5]&65535,'gate_after':v[5]>>16,
    'reserved':s['bridge_reserved'],'active_IO_4007_config':s['slot_config7'],
    'active_IO_4008_config':s['slot_config8'],'DSP_code_temporarily_written':True,
    'PCM_configuration_temporarily_changed':True,'duplex_audio_verified':False}
  raise MonitorFailure('PCM codec/BT crossbridge completion pending; do not retrigger')
 except MonitorFailure:raise
 except Exception as exc:raise MonitorFailure('PCM codec/BT crossbridge transport failed; program state unconfirmed: '+str(exc)) from exc
