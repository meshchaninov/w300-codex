"""Stream a prior phone recording into a live Codex voice session.

No Whisper, text-answer CLI, appendSpeech, Mac microphone or phone access.
Audio responses are consumed frame-by-frame. Disk output is diagnostic only;
handset live playback is NOT implemented by this Mac-only probe.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import time
import wave

import av
import numpy as np
from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription
from realtime_audio import PcmTrack

ROOT = Path(__file__).resolve().parents[1]


def read_pcm(path):
    chunks=[]
    resampler=av.AudioResampler(format='s16',layout='mono',rate=24000)
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            chunks.extend(f.to_ndarray().astype('<i2').tobytes() for f in resampler.resample(frame))
    chunks.extend(f.to_ndarray().astype('<i2').tobytes() for f in resampler.resample(None))
    raw=b''.join(chunks)
    if not 0<len(raw)<=24*24000*2:
        raise ValueError('Probe input must be at most 24 seconds')
    return raw


async def probe(args):
    os.umask(0o077)
    raw=read_pcm(args.input)
    interrupt_raw=read_pcm(args.interrupt) if args.interrupt else None
    if interrupt_raw:
        samples=np.frombuffer(interrupt_raw,dtype='<i2').astype(np.int32)
        voiced=np.flatnonzero(np.abs(samples)>500)
        if not len(voiced):raise ValueError('Interruption sample has no audible speech')
        start=max(0,int(voiced[0])-1200)
        interrupt_raw=interrupt_raw[start*2:]
    args.output.mkdir(parents=True,exist_ok=True)
    log=(args.output/'server.log').open('w')
    process=await asyncio.create_subprocess_exec(
        'codex','app-server','--stdio','--disable','shell_tool','--disable','multi_agent',
        '--disable','multi_agent_v2','--disable','apps','--disable','apply_patch_freeform',
        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=log)
    pc=RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track=PcmTrack();pc.addTrack(track);dc=pc.createDataChannel('oai-events')
    connected=asyncio.Event();events=asyncio.Queue();pending={};seq=0;thread=None
    tasks=[];frames=[];loud=[];trace=[];transcripts=[];items=[];backend_done=0
    backend_turns=[];backend_messages=[];backend_finished_at=None
    started=time.monotonic();capture=False;first_output=None;last_output=None
    report={'status':'starting','phone_access':False,'mac_microphone':False,
            'local_stt_used':False,'separate_text_pipeline_used':False,'append_speech_used':False,
            'codex_managed_handoffs':True}

    def event_log(method):
        trace.append({'seconds':round(time.monotonic()-started,3),'event':method})

    @pc.on('connectionstatechange')
    async def connection_changed():
        if pc.connectionState=='connected':connected.set()

    @dc.on('message')
    def data_message(data):
        try:obj=json.loads(data)
        except (ValueError,TypeError):return
        event_log('dc:'+obj.get('type','unknown'))

    @pc.on('track')
    def receive_track(remote):
        async def receive():
            nonlocal first_output,last_output
            resampler=av.AudioResampler(format='s16',layout='mono',rate=24000)
            while True:
                incoming=await remote.recv()
                if not capture:continue
                for frame in resampler.resample(incoming):
                    samples=frame.to_ndarray().reshape(-1)
                    frames.append(samples.astype('<i2').tobytes())
                    if np.max(np.abs(samples.astype(np.int32)))>200:
                        now=time.monotonic()
                        if first_output is None:
                            first_output=now
                            print('First live reply audio frame received.',flush=True)
                        last_output=now;loud.append(len(frames)-1)
                    if len(frames)>4000:raise ValueError('Audio capture limit exceeded')
        tasks.append(asyncio.create_task(receive()))

    async def send(obj):
        process.stdin.write((json.dumps(obj)+'\n').encode());await process.stdin.drain()

    async def reader():
        nonlocal backend_done,backend_finished_at
        while line:=await process.stdout.readline():
            obj=json.loads(line)
            if 'id' in obj and 'method' not in obj:
                future=pending.pop(obj['id'],None)
                if future and not future.done():future.set_result(obj)
            elif 'id' in obj:
                await send({'id':obj['id'],'error':{'code':-32601,'message':'Probe does not execute tools'}})
            else:
                method=obj.get('method','')
                if method=='turn/completed':
                    backend_done+=1;backend_finished_at=time.monotonic();event_log(method)
                    turn=obj.get('params',{}).get('turn',{})
                    backend_turns.append({'status':turn.get('status'),'error':turn.get('error')})
                if method=='item/completed':
                    item=obj.get('params',{}).get('item',{})
                    if item.get('type')=='agentMessage':backend_messages.append(item.get('text',''))
                if method.startswith('thread/realtime/'):
                    event_log(method);await events.put(obj)
        for future in pending.values():
            if not future.done():future.set_exception(RuntimeError('App server closed'))

    async def call(method,params):
        nonlocal seq
        seq+=1;future=asyncio.get_running_loop().create_future();pending[seq]=future
        await send({'id':seq,'method':method,'params':params})
        reply=await asyncio.wait_for(future,30)
        if 'error' in reply:raise RuntimeError(method+': '+str(reply['error']))
        return reply.get('result')

    reader_task=asyncio.create_task(reader())
    try:
        await call('initialize',{'clientInfo':{'name':'w300_realtime_probe','version':'1.0'},'capabilities':{'experimentalApi':True}})
        await send({'method':'initialized','params':{}})
        result=await call('thread/start',{'cwd':str(ROOT/'build/voice/runtime'),'ephemeral':True,
            'sandbox':'read-only','approvalPolicy':'never','baseInstructions':'Voice conversation test. No tools or actions.',
            'config':{'web_search':'disabled'},'environments':[]})
        thread=result['thread']['id']
        await pc.setLocalDescription(await pc.createOffer())
        instructions='Ты голосовой собеседник. Дослушивай вопрос целиком, не угадывай ещё не сказанные числа и даты. Если пользователь перебивает, прекрати прежний ответ и слушай новую реплику. Отвечай естественно по-русски, коротко, одной-двумя фразами. Отвечай на простые вопросы самостоятельно. Не используй инструменты. Не говори до вопроса пользователя.'
        await call('thread/realtime/start',{'threadId':thread,'outputModality':'audio',
            'transport':{'type':'webrtc','sdp':pc.localDescription.sdp},'voice':'cove','version':'v3',
            'model':'gpt-live-1-codex','includeStartupContext':False,'clientManagedHandoffs':False,
            'initialItems':[{'role':'developer','text':instructions}],'prompt':instructions})
        while True:
            event=await asyncio.wait_for(events.get(),30)
            if event['method']=='thread/realtime/error':raise RuntimeError(str(event['params']))
            if event['method']=='thread/realtime/sdp':
                await pc.setRemoteDescription(RTCSessionDescription(event['params']['sdp'],'answer'));break
        await asyncio.wait_for(connected.wait(),25)
        capture=True
        input_start=time.monotonic()
        print('Streaming the prior recording in 20 ms audio frames.',flush=True)
        async def feed_audio(data):
            beginning=time.monotonic()
            for offset in range(0,len(data),track.BYTES):
                await asyncio.sleep(max(0,beginning+offset/(track.RATE*2)-time.monotonic()))
                track.feed(data[offset:offset+track.BYTES].ljust(track.BYTES,b'\0'))
        await feed_audio(raw)
        input_end=time.monotonic()
        deadline=input_end+50
        interruption=None
        while time.monotonic()<deadline:
            if interrupt_raw and interruption is None and first_output and time.monotonic()-first_output>.3:
                report['interruption_sent_seconds']=time.monotonic()-started
                report['interruption_while_reply_audible']=last_output is not None and time.monotonic()-last_output<.15
                interruption=asyncio.create_task(feed_audio(interrupt_raw));tasks.append(interruption)
                print('Injecting second speech while reply is playing.',flush=True)
            # A short acknowledgement is not the completed substantive answer.
            delegated=any('delegation.created' in e['event'] for e in trace)
            if (last_output and time.monotonic()-last_output>4 and time.monotonic()-input_end>12
                    and any(t.get('role')=='assistant' for t in transcripts)
                    and (not interrupt_raw or (interruption is not None and interruption.done()
                         and sum(t.get('role')=='user' for t in transcripts)>=2
                         and sum(t.get('role')=='assistant' for t in transcripts)>=2))
                    and (not delegated or backend_done and time.monotonic()-backend_finished_at>15)):break
            try:event=await asyncio.wait_for(events.get(),.5)
            except asyncio.TimeoutError:continue
            if event['method']=='thread/realtime/error':raise RuntimeError(str(event['params']))
            if event['method']=='thread/realtime/transcript/done':transcripts.append(event['params'])
            if event['method']=='thread/realtime/itemAdded':items.append(event['params'])
            if 'handoff' in event['method']:report['handoff_requested']=True
        if not loud:raise RuntimeError('No audible direct realtime response received')
        audio=b''.join(frames[max(0,loud[0]-5):loud[-1]+11])
        with wave.open(str(args.output/'reply.wav'),'wb') as output:
            output.setnchannels(1);output.setsampwidth(2);output.setframerate(24000);output.writeframes(audio)
        report.update(status='direct_audio_reply_received',input_seconds=len(raw)/48000,
            first_reply_after_input_end_seconds=first_output-input_end,
            input_dropped_frames=track.dropped,reply_seconds=len(audio)/48000,
            delegated=any('delegation.created' in e['event'] for e in trace),backend_turns_completed=backend_done)
        if interrupt_raw:
            report['second_user_transcript_received']=sum(t.get('role')=='user' for t in transcripts)>=2
            report['second_assistant_transcript_received']=sum(t.get('role')=='assistant' for t in transcripts)>=2
            report['interruption_verified']=False  # Overlap alone does not prove cancellation.
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        if thread:
            try:await call('thread/realtime/stop',{'threadId':thread})
            except Exception:pass
        for task in tasks:task.cancel()
        await pc.close()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)
        reader_task.cancel();await asyncio.gather(reader_task,return_exceptions=True)
        if process.returncode is None:process.terminate()
        try:await asyncio.wait_for(process.wait(),5)
        except asyncio.TimeoutError:process.kill();await process.wait()
        log.close()
        report.update(transcripts=transcripts,events=trace,items=items,
                      backend_turns=backend_turns,backend_messages=backend_messages)
        (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({k:v for k,v in report.items() if k not in ('events','transcripts','items','backend_messages')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--interrupt',type=Path,help='Second recording, injected 300 ms after first reply audio')
    asyncio.run(probe(parser.parse_args()))
