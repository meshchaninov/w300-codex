"""Install/ping a verified DSP worker; never trigger a DSP read or write."""
import argparse,json,time
from datetime import datetime,timezone
from ram_loader_host import RamPhone,RamSerial,ROOT,validate_package
from auc_dispatch_capsule_host import snapshot
from build_dsp_block_reader import OUT,TAG
from build_ram_loader import sha
from bt_capsule_host import VOICE_SHA
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',required=True)
 ap.add_argument('--same-value-worker',action='store_true',help='Install/ping tag162; this never triggers its write command')
 ap.add_argument('--pause-worker',action='store_true',help='Install/ping tag164; no DSP stop/start is triggered')
 ap.add_argument('--quiesce-worker',action='store_true',help='Install/ping tag166; no PCM commands are triggered')
 ap.add_argument('--name-marker-worker',action='store_true',help='Install/ping tag168; no DSP writes or PCM stops')
 ap.add_argument('--pcm-monitor-worker',action='store_true',help='Install/ping tag170; no code writes or audio commands')
 ap.add_argument('--pcm-slot-worker',action='store_true',help='Install/ping tag172; no DSP operations yet')
 ap.add_argument('--pcm-loopback-worker',action='store_true',help='Install/ping tag174; no DSP operations yet')
 ap.add_argument('--pcm-capture-worker',action='store_true',help='Install/ping tag176; no DSP operations yet')
 ap.add_argument('--pcm-rolling-worker',action='store_true',help='Install/ping tag178; no DSP operations yet')
 ap.add_argument('--pcm-crossbridge-worker',action='store_true',help='Install/ping tag182; no DSP operations yet')
 ap.add_argument('--pcm-gain-worker',action='store_true',help='Install/ping tag180; no DSP operations yet')
 ap.add_argument('--codec-window',action='store_true',help='With --pcm-crossbridge-worker: tag189 new one-shot owner and active codec sample')
 ap.add_argument("--sample-trace",action="store_true",help="Install/ping tag196; no DSP operations")
 ap.add_argument("--mic-tail",action="store_true",help="Install/ping tag198; no DSP operations")
 ap.add_argument("--mic-long",action="store_true",help="Install/ping tag200; no DSP operations")
 ap.add_argument("--mic-audible",action="store_true",help="Install/ping tag204; no DSP operations")
 ap.add_argument("--mic-cancel",action="store_true",help="p18: cancellable bounded audio with ordered stop")
 ap.add_argument("--mic-speaking",action="store_true",help="p17: five-second speech window with handset cue")
 ap.add_argument("--mic-input",action="store_true",help="Install/ping tag209 input-state worker; no DSP operations")
 ap.add_argument('--call-probe',action='store_true',help='Install/ping fresh p19 15-second worker; no DSP operation')
 ap.add_argument('--call-repeat',action='store_true',help='Install/ping fresh p20; no DSP operation')
 a=ap.parse_args()
 if a.call_repeat:a.call_probe=True
 if a.call_probe:a.mic_cancel=True
 if a.mic_cancel:a.mic_speaking=True
 if a.mic_speaking:a.mic_input=True
 if a.mic_input:a.mic_audible=True
 if a.mic_audible:a.mic_long=True
 if a.mic_long:a.mic_tail=True
 if a.mic_tail and a.sample_trace:ap.error("Choose one trace variant")
 if a.mic_tail:a.codec_window=True;a.pcm_crossbridge_worker=True
 if a.sample_trace:a.codec_window=True;a.pcm_crossbridge_worker=True
 if a.codec_window and not a.pcm_crossbridge_worker:ap.error('--codec-window requires --pcm-crossbridge-worker')
 if sum((a.same_value_worker,a.pause_worker,a.quiesce_worker,a.name_marker_worker,a.pcm_monitor_worker,a.pcm_slot_worker,a.pcm_loopback_worker,a.pcm_capture_worker,a.pcm_rolling_worker,a.pcm_gain_worker,a.pcm_crossbridge_worker))>1:ap.error('Choose one worker')
 out=ROOT/'build/dsp-pcm-mic-cancel-v1' if a.mic_cancel else ROOT/'build/dsp-pcm-mic-speaking-v1' if a.mic_speaking else ROOT/'build/dsp-pcm-mic-input-v1' if a.mic_input else ROOT/'build/dsp-pcm-mic-audible-v1' if a.mic_audible else ROOT/'build/dsp-pcm-mic-long-v1' if a.mic_long else ROOT/'build/dsp-pcm-mic-v1' if a.mic_tail else ROOT/'build/dsp-pcm-trace-v1' if a.sample_trace else ROOT/'build/dsp-pcm-codec-window-v1' if a.codec_window else ROOT/'build/dsp-pcm-crossbridge-v1' if a.pcm_crossbridge_worker else ROOT/'build/dsp-pcm-gain-v1' if a.pcm_gain_worker else ROOT/'build/dsp-pcm-rolling-v1' if a.pcm_rolling_worker else ROOT/'build/dsp-pcm-capture-v1' if a.pcm_capture_worker else ROOT/'build/dsp-pcm-loopback-v1' if a.pcm_loopback_worker else ROOT/'build/dsp-pcm-slot-v1' if a.pcm_slot_worker else ROOT/'build/dsp-pcm-monitor-v1' if a.pcm_monitor_worker else ROOT/'build/dsp-name-marker-v1' if a.name_marker_worker else ROOT/'build/dsp-pcm-pause-v2' if a.quiesce_worker else ROOT/'build/dsp-pcm-pause-v1' if a.pause_worker else ROOT/'build/dsp-same-value-v1' if a.same_value_worker else OUT
 tag=214 if a.mic_cancel else 211 if a.mic_speaking else 209 if a.mic_input else 204 if a.mic_audible else 200 if a.mic_long else 198 if a.mic_tail else 196 if a.sample_trace else 189 if a.codec_window else 182 if a.pcm_crossbridge_worker else 180 if a.pcm_gain_worker else 178 if a.pcm_rolling_worker else 176 if a.pcm_capture_worker else 174 if a.pcm_loopback_worker else 172 if a.pcm_slot_worker else 170 if a.pcm_monitor_worker else 168 if a.name_marker_worker else 166 if a.quiesce_worker else 164 if a.pause_worker else 162 if a.same_value_worker else TAG
 if a.call_probe:out=ROOT/'build/dsp-pcm-call-probe-v1';tag=216
 if a.call_repeat:out=ROOT/'build/dsp-pcm-call-repeat-v1';tag=221
 blob=(out/'capsule.ram').read_bytes();voice=(ROOT/'build/ram-loader/voice.ram').read_bytes()
 v=json.loads((out/'verification.json').read_text())
 assert v['passed'] and v['launcher_sha256']==sha(blob) and sha(voice)==VOICE_SHA
 validate_package(blob);validate_package(voice)
 report={'status':'started','flash_writes':False,'DSP_reads':False,'DSP_writes':False,'worker_tag':tag,'snapshots':[],'launcher_sha256':sha(blob)}
 path=ROOT/'reports'/('dsp-block-ping-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');serial=None
 try:
  serial=RamSerial(a.port);p=RamPhone(serial);p.identify();s=p.state();report['initial_state']=s
  if not s or not s['open'] or s['mode'] not in (0,1):raise RuntimeError('Idle open RAM screen required')
  sid=s['sid'];p.upload(sid,blob);assert p.request(5,sid)==tag
  for _ in range(20):
   time.sleep(.25);s=snapshot(p,sid,expected_tag=tag);report['snapshots'].append(s)
   if s['error'] or s['hook_error']:raise RuntimeError('Worker error; no retry')
   if not s['busy'] and not s['phase'] and s['outcome']==2:break
  else:raise TimeoutError('Worker ping pending; no retry')
  report['ping']=s;p.upload(sid,voice);report['final_state']=p.state()
  report.update(status='completed',voice_restored_without_start=True);print('DSP worker ping completed; no DSP reads or writes.',flush=True)
 except BaseException as exc:report.update(status='failed',error=str(exc));raise
 finally:
  if serial:serial.close()
  report['USB_released']=True;path.write_text(json.dumps(report,indent=2)+'\n');print(path,flush=True)
if __name__=='__main__':main()
