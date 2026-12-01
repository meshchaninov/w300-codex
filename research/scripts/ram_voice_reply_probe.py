"""Run the current voice RAM module and deliver an already generated private reply."""
import argparse,json,math,time
from pathlib import Path
from ram_voice_host import VoicePhone
from ram_loader_host import RamPhone,RamSerial,OUT
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source',type=Path,default=ROOT/'build/voice/ram-sessions/20261129T153644196337Z/turn-00001');args=parser.parse_args()
SOURCE=args.source.resolve()
report={'status':'starting','flash_writes':False,'obex_used':False,'reused_reply_from':str(SOURCE)}
serial=None;sid=None;started=False
try:
 serial=RamSerial('/dev/cu.usbmodem21302');serial.transaction_limit=20000
 ram=RamPhone(serial);ram.identify();s=ram.state()
 if ram.version!=3 or not s or not s['open']:raise ValueError('Open resident v3 screen first')
 sid=s['sid'];report['module']=ram.upload(sid,(OUT/'voice.ram').read_bytes());started=True;ram.request(5,sid)
 voice=VoicePhone(ram,sid);deadline=time.monotonic()+25
 while time.monotonic()<deadline:
  state=voice.state()
  if state['state']==2:break
  if state['state']==4:raise RuntimeError('Phone audio error')
  time.sleep(.5)
 else:raise TimeoutError('Recorder did not stop')
 print('Recorder stopped; testing reply transfer.',flush=True)
 meta=json.loads((SOURCE/'worker.json').read_text())['reply'];data=(SOURCE/'codex-reply-01.mp3').read_bytes()
 report['reply']=voice.upload(state,data,math.ceil(meta['duration_seconds']*1000))
 deadline=time.monotonic()+5
 while time.monotonic()<deadline:
  now=voice.state()
  if now['state']==3:break
  time.sleep(.2)
 else:raise TimeoutError('Playback not acknowledged')
 print('Phone playback started.',flush=True);report['playback_started']=True
 deadline=time.monotonic()+45
 while time.monotonic()<deadline:
  if voice.state()['state']!=3:break
  time.sleep(.5)
 ram.stop(sid);started=False;report['status']='completed'
except BaseException as exc:
 report.update(status='failed',error=str(exc));raise
finally:
 if started:
  try:
   s=ram.state()
   if s and s['sid']==sid and s['open'] and s['tag']==100:ram.stop(sid);report['module_stopped']=True
  except Exception as exc:report['cleanup_error']=str(exc)
 if serial:serial.close()
 report['usb_released']=True
 p=ROOT/'reports/ram-voice-reply-probe.json';p.write_text(json.dumps(report,indent=2)+'\n')
 print('Report:',p,flush=True)
