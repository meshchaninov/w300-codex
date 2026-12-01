"""One explicit temporary executable monitor, with authoritative rollback check."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=179
class MonitorFailure(RuntimeError):
 def __init__(self,message,unconfirmed=True):
  super().__init__(message);self.program_unconfirmed=unconfirmed
def run(p,sid,log,sleep=time.sleep):
 previous=snapshot(p,sid,19,expected_tag=TAG);log.append(previous)
 if previous['busy'] or previous['active']:raise MonitorFailure('PCM rolling RX capture already active')
 if previous['samples'][7]:raise MonitorFailure('PCM rolling RX capture already used',False)
 try:
  log.append(snapshot(p,sid,18,expected_tag=TAG))
  for _ in range(160):
   sleep(.1);s=snapshot(p,sid,19,expected_tag=TAG);log.append(s)
   if s['error'] or s['hook_error']:raise MonitorFailure('PCM rolling RX capture callback state not confirmed')
   if s['tag']==previous['tag'] or s['busy'] or s['phase'] or s['outcome']!=1:continue
   v=s['samples'];restored=v[1]==12 and v[2]==0x68b5b0d8 and v[4]==0x10001
   if (not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,12,0x68b5b0d8,3,0x10001] or not 1167<=v[6]<=8192 or
       v[7]!=((12<<16)|111) or (s['rx_capture_state']&65535)!=1 or (s['rx_capture_state']>>16)>4096 or (v[5]&65535)!=v[5]>>16):
    raise MonitorFailure('PCM execution/rollback not verified: '+str(v),not restored)
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
    'RX_capture_probe_completed':True,'samples_captured':(s['rx_capture_state']>>16)>0,'RX_batches':s['rx_capture_state']>>16,'RX_samples_drained':(s['rx_capture_state']>>16)*4,'capture_window_ms':40,'physical_slot_config_restored':True,'original_code_restored':True,'original_code_FNV':v[2],
    'restored_local_flags':v[4],'port_commands':v[7]>>16,'DSP_window_write_commands':v[7]&65535,'code_pair_write_commands':110,'mode_write_commands':1,
    'polls':v[6],'gate_before':v[5]&65535,'gate_after':v[5]>>16,
    'BT_RX_samples_u16':[s['rx_samples01']>>16,s['rx_samples01']&65535,s['rx_samples23']>>16,s['rx_samples23']&65535],
    'capture_state':s['rx_capture_state'],'DSP_code_temporarily_written':True,
    'PCM_configuration_temporarily_changed':True,'duplex_audio_verified':False}
  raise MonitorFailure('PCM rolling RX capture completion pending; do not retrigger')
 except MonitorFailure:raise
 except Exception as exc:raise MonitorFailure('PCM rolling RX capture transport failed; program state unconfirmed: '+str(exc)) from exc
