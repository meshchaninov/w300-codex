"""Bounded native Codex app-server voice probe; no API key or device microphone."""
import asyncio,base64,json,time,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/voice/codex-voice-probe';OUT.mkdir(exist_ok=True)
async def main():
 log=(OUT/'server.log').open('w');p=await asyncio.create_subprocess_exec('codex','app-server','--stdio','--disable','shell_tool','--disable','multi_agent','--disable','multi_agent_v2','--disable','apps','--disable','apply_patch_freeform',stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=log)
 seq=0;pending={};events=asyncio.Queue();trace=[];thread=None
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
  await call('thread/realtime/start',{'threadId':thread,'outputModality':'audio','transport':{'type':'websocket'},'voice':'cove','version':'v3','includeStartupContext':False,'clientManagedHandoffs':True,'prompt':'Озвучивай предоставленный текст точно, естественным тёплым разговорным голосом по-русски. Не добавляй вступлений и других слов.'})
  await call('thread/realtime/appendSpeech',{'threadId':thread,'text':'Привет! Теперь я говорю голосом Codex. Ты меня хорошо слышишь?'})
  chunks=[];fmt=None;last=None;deadline=time.monotonic()+45
  while time.monotonic()<deadline:
   try:event=await asyncio.wait_for(events.get(),1)
   except asyncio.TimeoutError:
    if chunks and time.monotonic()-last>5:break
    continue
   method=event['method'];params=event.get('params',{})
   if method=='thread/realtime/error':raise RuntimeError(str(params))
   if method=='thread/realtime/outputAudio/delta':
    a=params['audio'];data=base64.b64decode(a['data'],validate=True);current=(a['sampleRate'],a['numChannels'])
    if fmt and fmt!=current:raise ValueError('Audio format changed')
    fmt=current
    if a.get('samplesPerChannel') is not None and len(data)!=a['samplesPerChannel']*a['numChannels']*2:raise ValueError('Unexpected sample width')
    chunks.append(data);last=time.monotonic()
    if sum(map(len,chunks))>3000000:raise ValueError('Audio exceeds probe limit')
   elif method=='thread/realtime/closed':break
  if not chunks:raise RuntimeError('No voice audio received')
  raw=b''.join(chunks)
  with wave.open(str(OUT/'sample.wav'),'wb') as f:f.setnchannels(fmt[1]);f.setsampwidth(2);f.setframerate(fmt[0]);f.writeframes(raw)
  report.update(audio_received=True,bytes=len(raw),sample_rate=fmt[0],channels=fmt[1],seconds=len(raw)/(fmt[0]*fmt[1]*2))
  print('Codex audio received:',report,flush=True)
 except BaseException as exc:report['error']=str(exc);raise
 finally:
  if thread:
   try:await call('thread/realtime/stop',{'threadId':thread})
   except Exception:pass
  reader_task.cancel()
  if p.returncode is None:p.terminate()
  try:await asyncio.wait_for(p.wait(),5)
  except asyncio.TimeoutError:p.kill();await p.wait()
  log.close();report['events']=trace;(OUT/'report.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':asyncio.run(main())
