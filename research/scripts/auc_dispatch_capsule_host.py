"""Observe one unchanged AUC accessory request, then restore the stable RAM module."""
import argparse,json,struct,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from build_auc_dispatch_capsule import OUT
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA

def snapshot(p,sid,command=0,expected_tag=147):
 s=p.state()
 if not s or s['sid']!=sid or not s['open'] or s['tag']!=expected_tag or s['mode']!=2:raise RuntimeError('Observer screen changed')
 n=p.request(8,sid,1,command<<8,*([0]*31));r=p.command(9,sid,p.last_sequence)
 extended=expected_tag in (168,169,170,171,172,173,174,175,176,177,178,179,180,181,182,183,189,190,195,196,197,198,199,200,201,204,205,207,209,210,211,212,214,215,216,217,218,221,222);size=128 if extended else 116
 if n!=size or not r.startswith('+ERAM:D,'):raise RuntimeError('Bad observer response')
 b=bytes.fromhex(r.split(',')[1]);v=struct.unpack('<'+('32I' if extended else '29I'),b)
 result=dict(zip(('phase','tag','error','unused','outcome','ignored','busy','cancel','active','hook_error','calls','auc_calls','last_type','last_value','callback_pid','sampled'),v[:16]),samples=list(v[16:24]),callback_pointer=v[24],auc_pid=v[25],pid=v[26],code=v[27],crc=v[28])
 if expected_tag in (168,169):result.update(marker_writes=v[29],marker_state=v[30],marker_offset=v[31])
 if expected_tag in (170,171):result.update(monitor_control=v[29],monitor_status=v[30],monitor_mask=v[31])
 if expected_tag in (172,173):result.update(slot_status=v[29],slot_config7=v[30],slot_config8=v[31])
 if expected_tag in (174,175,180,181):result.update(fifo_last_sample=v[29],slot_config7=v[30],slot_config8=v[31])
 if expected_tag in (182,183):result.update(bridge_reserved=v[29],slot_config7=v[30],slot_config8=v[31])
 if expected_tag in (189,190,195):
  packed=struct.pack('<II',v[29],(v[30]>>16)|(v[31]&0xffff0000))
  result.update(codec_window_hex=packed.hex(),codec_capture_seen=bool(packed[7]&128),
    codec_registers={hex(reg):value for reg,value in zip((0xc0,0xc2,0xc5,0xc6,0xc9,0xcc,0xce),packed[:7])},
    codec_software_flags=packed[7],slot_config7=v[30]&65535,slot_config8=v[31]&65535)
 if expected_tag in (196,197):
  packed=struct.pack('<I',(v[30]>>16)|(v[31]&0xffff0000))
  bt=v[29]>>16;mic=v[29]&65535
  result.update(trace_samples_hex=f'{v[29]:08x}',bt_rx_sample=bt,local_rx_sample=mic,
    bt_rx_matches_sentinel=bt==0xa55a,local_rx_matches_sentinel=mic==0x5aa5,
    codec_capture_seen=bool(packed[3]&128),codec_partial_hex=packed.hex(),
    codec_registers={hex(reg):value for reg,value in zip((0xc9,0xcc,0xce),packed[:3])},
    codec_software_flags=packed[3],slot_config7=v[30]&65535,slot_config8=v[31]&65535)
 if expected_tag in (198,199,200,201,204,205,207,209,210,211,212,214,215,216,217,218,221,222):
  if v[29]>65535:raise RuntimeError('Invalid microphone sample width')
  packed=struct.pack('<I',(v[30]>>16)|(v[31]&0xffff0000));mic=v[29]
  result.update(mic_last_sample=mic,mic_last_sample_signed=mic if mic<32768 else mic-65536,
    mic_matches_sentinel=mic==0x5aa5,codec_capture_seen=bool(packed[3]&128),
    codec_partial_hex=packed.hex(),codec_registers={hex(reg):value for reg,value in zip((0xc0,0xc5,0xc9) if expected_tag in (209,210,211,212,214,215,216,217,218,221,222) else (0xc9,0xcc,0xce),packed[:3])},
    codec_software_flags=packed[3],slot_config7=v[30]&65535,slot_config8=v[31]&65535)
 if expected_tag in (209,210,211,212,214,215,216,217,218,221,222):
  result.update(codec_input_active=bool(packed[3]&32),codec_flag_bit5='native_input_state23')
 if expected_tag in (176,177,178,179):result.update(rx_samples01=v[29],rx_samples23=v[30],rx_capture_state=v[31])
 return result
def wait(p,sid,outcome,log):
 for _ in range(20):
  time.sleep(.25);s=snapshot(p,sid);log.append(s)
  if s['error'] or s['hook_error']:raise RuntimeError('Observer error; no retry')
  if not s['busy'] and not s['phase'] and s['outcome']==outcome:return s
 raise TimeoutError('Observer still pending; resident code retained')
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True);a=ap.parse_args()
 blob=(OUT/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 verify=json.loads((OUT/'verification.json').read_text())
 assert verify['passed'] and verify['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'flash_writes':False,'audio':False,'DSP_writes':False,'status':'started','snapshots':[],'launcher_sha256':sha(blob)}
 path=ROOT/'reports'/('auc-dispatch-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==147
  report['ping']=wait(p,sid,2,report['snapshots']);print('Observer ready',flush=True)
  report['start']=snapshot(p,sid,1);result=wait(p,sid,1,report['snapshots']);report['result']=result
  assert not result['active'] and result['callback_pointer']==0x448fc949
  assert result['auc_calls']==1 and result['calls']==2 and result['sampled']==1 and result['callback_pid']==result['auc_pid']
  print('Observed:',result,flush=True)
  p.upload(sid,voice);report['final_state']=p.state();report['working_voice_restored_without_start']=True;report['status']='completed'
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print('Report:',path,flush=True)
if __name__=='__main__':main()
