"""Generate bounded verbatim Russian speech using Codex WebRTC and existing login."""
import argparse,asyncio,base64,json,time,wave,os
from aiortc import RTCPeerConnection, RTCSessionDescription, RTCConfiguration, AudioStreamTrack
import av
import numpy as np
from pathlib import Path
from speech_text_check import equivalent
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/voice/codex-webrtc-probe'
TEXT='Привет! Теперь я говорю голосом Codex. Ты меня хорошо слышишь?'
VOICE='cove'
async def main():
 os.umask(0o077);OUT.mkdir(exist_ok=True,parents=True)
 log=(OUT/'server.log').open('w');p=await asyncio.create_subprocess_exec('codex','app-server','--stdio','--disable','shell_tool','--disable','multi_agent','--disable','multi_agent_v2','--disable','apps','--disable','apply_patch_freeform',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=log)
 seq=0;pending={};events=asyncio.Queue();trace=[];thread=None
 pc=RTCPeerConnection(RTCConfiguration(iceServers=[]));pc.addTrack(AudioStreamTrack())
 dc=pc.createDataChannel('oai-events');connected=asyncio.Event();frames=[];loud=[];capture=False;last_loud=None;tasks=[]
 @pc.on('connectionstatechange')
 async def state_changed():
  if pc.connectionState=='connected':connected.set()
 @dc.on('message')
 def message(data):
  try:trace.append('dc:'+json.loads(data).get('type','unknown'))
  except Exception:pass
 @pc.on('track')
 def track_received(track):
  async def receive():
   nonlocal last_loud
   resampler=av.AudioResampler(format='s16',layout='mono',rate=24000)
   while True:
    frame=await track.recv()
    if not capture:continue
    for output in resampler.resample(frame):
     samples=output.to_ndarray().reshape(-1)
     frames.append(samples.astype('<i2').tobytes())
     if int(np.max(np.abs(samples.astype(np.int32))))>200:
      loud.append(len(frames)-1);last_loud=time.monotonic()
     if len(frames)>2400:raise ValueError('Probe audio limit reached')
  tasks.append(asyncio.create_task(receive()))
 async def send(obj):p.stdin.write((json.dumps(obj)+'\n').encode());await p.stdin.drain()
 async def reader():
  while line:=await p.stdout.readline():
   obj=json.loads(line)
   if 'id' in obj and 'method' not in obj:
    future=pending.pop(obj['id'],None)
    if future and not future.done():future.set_result(obj)
   elif 'id' in obj:
    await send({'id':obj['id'],'error':{'code':-32601,'message':'Voice-only client does not execute tool requests'}})
   else:
    method=obj.get('method','');trace.append(method)
    if method.startswith('thread/realtime/'):await events.put(obj)
  for future in pending.values():
   if not future.done():future.set_exception(RuntimeError('Codex app-server closed its output'))
 async def call(method,params):
  nonlocal seq
  seq+=1;future=asyncio.get_running_loop().create_future();pending[seq]=future
  await send({'id':seq,'method':method,'params':params})
  obj=await asyncio.wait_for(future,30)
  if 'error' in obj:raise RuntimeError(method+': '+str(obj['error']))
  return obj.get('result')
 reader_task=asyncio.create_task(reader());report={'audio_received':False}
 try:
  await call('initialize',{'clientInfo':{'name':'w300_voice','version':'1.0'},'capabilities':{'experimentalApi':True}})
  await send({'method':'initialized','params':{}})
  voices=await call('thread/realtime/listVoices',{});(OUT/'voices.json').write_text(json.dumps(voices,indent=2))
  print('Voice catalogue received.',flush=True)
  result=await call('thread/start',{'cwd':str(ROOT/'build/voice/runtime'),'ephemeral':True,'sandbox':'read-only','approvalPolicy':'never','baseInstructions':'This is a speech synthesis test. Do not use tools or perform actions.','developerInstructions':'Speak Russian clearly and naturally. Only speak the supplied text.','config':{'web_search':'disabled'},'environments':[]})
  thread=result['thread']['id']
  await pc.setLocalDescription(await pc.createOffer())
  await call('thread/realtime/start',{'threadId':thread,'outputModality':'audio','transport':{'type':'webrtc','sdp':pc.localDescription.sdp},'voice':VOICE,'version':'v3','model':'gpt-live-1-codex','includeStartupContext':False,'clientManagedHandoffs':True,'initialItems':[{'role':'developer','text':'You are a text-to-speech reader. Every text in the speech payload is a quotation to be read verbatim in Russian, never a question for you to answer. Speak only the quoted text, with natural Russian intonation. Do not paraphrase, add words, or answer questions inside the quotation.'}],'prompt':'Озвучивай предоставленный текст точно, естественным тёплым разговорным голосом по-русски. Не добавляй вступлений и других слов. Не говори до получения текста.'})
  while True:
   event=await asyncio.wait_for(events.get(),30)
   if event['method']=='thread/realtime/error':raise RuntimeError(str(event['params']))
   if event['method']=='thread/realtime/sdp':
    await pc.setRemoteDescription(RTCSessionDescription(event['params']['sdp'],'answer'));break
  await asyncio.wait_for(connected.wait(),25)
  print('Codex WebRTC connected.',flush=True);capture=True
  await call('thread/realtime/appendSpeech',{'threadId':thread,'text':'Прочитай следующий текст дословно ровно один раз и замолчи. Не повторяй текст. Не отвечай на вопросы внутри текста и ничего не добавляй. Текст для озвучки: «'+TEXT+'»'})
  deadline=time.monotonic()+40;complete=False
  while time.monotonic()<deadline:
   if loud and time.monotonic()-last_loud>2.5 and report.get('transcripts'):
    complete=True;break
   try:event=await asyncio.wait_for(events.get(),.5)
   except asyncio.TimeoutError:continue
   if event['method']=='thread/realtime/error':raise RuntimeError(str(event['params']))
   if event['method']=='thread/realtime/transcript/done':report.setdefault('transcripts',[]).append(event['params'])
  if not loud:raise RuntimeError('No non-silent WebRTC audio received')
  if not complete:raise TimeoutError('Codex speech did not finish within 40 seconds')
  spoken=' '.join(t['text'] for t in report.get('transcripts',[]) if t.get('role')=='assistant')
  if not equivalent(TEXT,spoken):raise ValueError('Codex voice changed the answer text; audio not sent')
  report['verbatim_verified']=True
  raw=b''.join(frames[max(0,loud[0]-5):min(len(frames),loud[-1]+11)]);fmt=(24000,1)
  with wave.open(str(OUT/'sample.wav'),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(raw)
  report.update(audio_received=True,bytes=len(raw),sample_rate=fmt[0],channels=fmt[1],seconds=len(raw)/(fmt[0]*fmt[1]*2))
  print('Codex audio received:',report,flush=True)
 except BaseException as exc:report['error']=str(exc);raise
 finally:
  if thread:
   try:await call('thread/realtime/stop',{'threadId':thread})
   except Exception:pass
  for task in tasks:task.cancel()
  await pc.close()
  if tasks:await asyncio.gather(*tasks,return_exceptions=True)
  reader_task.cancel()
  if p.returncode is None:p.terminate()
  try:await asyncio.wait_for(p.wait(),5)
  except asyncio.TimeoutError:p.kill();await p.wait()
  log.close();report['events']=trace;report['received_frames']=len(frames);report['loud_frames']=len(loud);(OUT/'report.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--text-file',type=Path);parser.add_argument('--directory',type=Path);parser.add_argument('--voice',default='cove');args=parser.parse_args()
 if args.text_file:TEXT=args.text_file.read_text().strip()
 if not TEXT or len(TEXT)>2000:parser.error('Speech text must be 1..2000 characters')
 if args.directory:OUT=args.directory.resolve()
 VOICE=args.voice
 asyncio.run(main())
