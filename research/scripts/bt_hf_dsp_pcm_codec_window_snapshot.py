"""One explicit temporary executable monitor, with authoritative rollback check."""
import time
from auc_dispatch_capsule_host import snapshot
TAG=190
class MonitorFailure(RuntimeError):
 def __init__(self,message,unconfirmed=True):
  super().__init__(message);self.program_unconfirmed=unconfirmed
def preflight_refused_without_mutation(s):
 """Only an authenticated completed initial hash check may allow cleanup.

 Stage1 precedes pause_used and every native port/DSP write. 192 reads and
 error4 identify the full original-code fingerprint refusal. Never infer
 this from a timeout, an incomplete callback, or a later restoration error.
 """
 v=s['samples']
 return (not s['error'] and not s['hook_error'] and not s['busy'] and
  not s['phase'] and s['outcome']==1 and s['sampled']==1 and not s['active'] and
  s['callback_pointer']==0x448fc949 and s['auc_calls']==1 and
  s['callback_pid']==s['auc_pid'] and v[:5]==[4,1,0,0,0] and
  v[6]==192 and v[7]==0 and (v[5]&65535)==v[5]>>16)
def run(p,sid,log,sleep=time.sleep,expected_tag=TAG):
 previous=snapshot(p,sid,19,expected_tag=expected_tag);log.append(previous)
 if previous['busy'] or previous['active']:raise MonitorFailure('PCM codec/BT crossbridge already active')
 if previous['samples'][7]:raise MonitorFailure('PCM codec/BT crossbridge already used',False)
 try:
  log.append(snapshot(p,sid,18,expected_tag=expected_tag))
  for _ in range(160):
   sleep(.1);s=snapshot(p,sid,19,expected_tag=expected_tag);log.append(s)
   if s['error'] or s['hook_error']:raise MonitorFailure('PCM codec/BT crossbridge callback state not confirmed')
   if s['tag']==previous['tag'] or s['busy'] or s['phase'] or s['outcome']!=1:continue
   v=s['samples'];restored=v[1]==12 and v[2]==0x68b5b0d8 and v[4]==0x10001
   if preflight_refused_without_mutation(s):
    raise MonitorFailure('DSP image fingerprint differs; no DSP writes or port commands were issued',False)
   if (not s['codec_capture_seen'] or not s['sampled'] or s['active'] or s['callback_pointer']!=0x448fc949 or
       s['auc_calls']!=1 or s['callback_pid']!=s['auc_pid'] or
       v[:5]!=[0,12,0x68b5b0d8,3,0x10001] or not 1203<=v[6]<=8192 or
       v[7]!=((12<<16)|149) or s['slot_config7']!=0x3000 or s['slot_config8']!=0x1010 or (v[5]&65535)!=v[5]>>16):
    raise MonitorFailure('PCM execution/rollback not verified: '+str(v),not restored)
   return {'generation_tag':s['tag'],'worker_pid':s['pid'],
    'crossbridge_probe_completed':True,'microphone_earpiece_verified':False,'physical_slot_config_restored':True,'original_code_restored':True,'original_code_FNV':v[2],
    'restored_local_flags':v[4],'port_commands':v[7]>>16,'DSP_window_write_commands':v[7]&65535,'code_pair_write_commands':148,'mode_write_commands':1,
    'polls':v[6],'gate_before':v[5]&65535,'gate_after':v[5]>>16,
    **({k:s[k] for k in ('mic_last_sample','mic_last_sample_signed','mic_matches_sentinel','codec_partial_hex')} if expected_tag in (199,201,205,207,210,212) else {k:s[k] for k in ('trace_samples_hex','bt_rx_sample','local_rx_sample','bt_rx_matches_sentinel','local_rx_matches_sentinel','codec_partial_hex')} if expected_tag==197 else {'codec_window_hex':s['codec_window_hex']}),
    **({k:s[k] for k in ('codec_input_active','codec_flag_bit5')} if expected_tag in (210,212) else {}),
    'codec_registers':s['codec_registers'],'codec_software_flags':s['codec_software_flags'],'codec_physical_readback':False,'active_IO_4007_config':s['slot_config7'],
    'active_IO_4008_config':s['slot_config8'],'DSP_code_temporarily_written':True,
    'PCM_configuration_temporarily_changed':True,'duplex_audio_verified':False}
  raise MonitorFailure('PCM codec/BT crossbridge completion pending; do not retrigger')
 except MonitorFailure:raise
 except Exception as exc:raise MonitorFailure('PCM codec/BT crossbridge transport failed; program state unconfirmed: '+str(exc)) from exc
