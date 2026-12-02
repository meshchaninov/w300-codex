"""Live W300 CoreAudio <-> Codex WebRTC session, without audio files.

Requires a separately supervised native phone audio lease. This process never
patches or restores the phone. Its parent must close the lease on any outcome.
With --control-stdin, JSON 'network_ready' precedes a required 'start' line;
subsequent 'stop' or stdin EOF ends the session. Logs contain event names and
final transcripts, never credentials, SDP, or raw microphone audio.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import time
import wave

from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription
from live_audio_pipe import LiveAudioPipe
from realtime_audio import PcmTrack
from voice_agent import ApprovalBridge, activity, choose_model, server_command, thread_settings, VOICE_INSTRUCTIONS, validate_agent_prompt, prompt_with_preferences

ROOT = Path(__file__).resolve().parents[1]
SERVER_LINE_LIMIT = 16 * 1024 * 1024


async def open_server_process(command, log):
    # Browser/tool results can include images or large accessibility trees in
    # one JSON-RPC line. asyncio's 64 KiB default otherwise kills the reader.
    return await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=log, limit=SERVER_LINE_LIMIT,
        env={k:v for k,v in os.environ.items() if k != 'W300_AGENT_PROMPT'})


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), ensure_ascii=False), flush=True)


async def wait_audio_start(reader, agent=None, app=None):
    # Settings may arrive while the network/phone is still preparing. They are
    # not an audio START and must not abort a valid subsequent call.
    while True:
        command = (await reader.readline()).strip()
        if command in (b'', b'stop', b'release'): return False
        if command == b'start': return True
        if command.startswith(b'{') and agent is not None:
            message = json.loads(command)
            if message.get('command') == 'set_auto_approve_tools':
                await agent.set_auto_approve(app, message.get('enabled'))
                continue
        raise ValueError('Expected start command before opening microphone')


async def watch_control(reader, stopped, released, agent=None, app=None):
    try:
        while line := await reader.readline():
            command = line.strip()
            if command == b'stop':
                stopped.set()
            elif command == b'release':
                return
            elif command.startswith(b'{') and agent is not None:
                try:
                    message = json.loads(command)
                    if message.get('command') == 'set_auto_approve_tools':
                        await agent.set_auto_approve(app, message.get('enabled'))
                    else:
                        await agent.answer(app, message)
                except (ValueError, KeyError, TypeError) as exc:
                    emit('agent_response_error', detail=str(exc))
            else:
                raise ValueError('Unknown voice control command')
    finally:
        # Parent exit/EOF must never leave an orphaned audio device open.
        stopped.set()
        released.set()


async def wait_audio_release(pipe, released):
    tasks = [asyncio.create_task(released.wait()), asyncio.create_task(pipe.ended.wait())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class AppServer:
    def __init__(self, process, request_handler=None, observer=None):
        self.process = process
        self.pending = {}
        self.sequence = 0
        self.events = asyncio.Queue(maxsize=256)
        self.request_handler = request_handler
        self.observer = observer
        self.task = asyncio.create_task(self.read())

    async def send(self, obj):
        self.process.stdin.write((json.dumps(obj) + '\n').encode())
        await asyncio.wait_for(self.process.stdin.drain(), 5)

    async def call(self, method, params):
        self.sequence += 1
        key = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[key] = future
        try:
            await self.send(dict(id=key, method=method, params=params))
            result = await asyncio.wait_for(future, 30)
            if 'error' in result:
                raise RuntimeError(method + ': ' + str(result['error']))
            return result.get('result')
        finally:
            self.pending.pop(key, None)

    async def read(self):
        failure = 'Codex app server closed'
        failure_type = 'EOF'
        try:
            while line := await self.process.stdout.readline():
                obj = json.loads(line)
                if self.observer and 'method' in obj:
                    self.observer(obj)
                if 'id' in obj and 'method' not in obj:
                    future = self.pending.get(obj['id'])
                    if future and not future.done(): future.set_result(obj)
                elif 'id' in obj:
                    if self.request_handler:
                        await self.request_handler(self, obj)
                    else:
                        await self.send(dict(id=obj['id'], error=dict(code=-32601, message='Voice client does not execute tools')))
                elif obj.get('method', '').startswith(('thread/realtime/', 'item/', 'turn/')) or obj.get('method') == 'error':
                    # Deltas are not needed; a final transcript is retained.
                    if obj['method'] != 'thread/realtime/transcript/delta' and not obj['method'].endswith('/delta'):
                        self.events.put_nowait(obj)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = str(exc)
            failure_type = type(exc).__name__
        finally:
            for future in self.pending.values():
                if not future.done(): future.set_exception(RuntimeError(failure))
            if not self.events.full():
                self.events.put_nowait(dict(method='client/closed', params=dict(
                    message=failure[:1000], error_type=failure_type)))


async def run(args):
    custom_prompt = validate_agent_prompt(os.environ.get('W300_AGENT_PROMPT','')) if args.agent_mode else ''
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True)
    # A coordinator may already own report.json in this directory. Reserve
    # our own file instead of overwriting its cleanup evidence or transcript.
    report_path = args.output / 'report.json'
    for index in range(1000):
        try:
            with report_path.open('x'):
                pass
            break
        except FileExistsError:
            report_path = args.output / ('voice-report.json' if index == 0 else f'voice-report-{index}.json')
    else:
        raise RuntimeError('No unused voice report filename available')
    log = (args.output / 'server.log').open('w')
    process = await open_server_process(server_command(args.agent_mode), log)
    agent = ApprovalBridge(emit, auto_approve=args.auto_approve_tools) if args.agent_mode else None
    app = AppServer(process, agent.request if agent else None)
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track = PcmTrack(); pc.addTrack(track)
    dc = pc.createDataChannel('oai-events')
    connected = asyncio.Event(); stopped = asyncio.Event(); released = asyncio.Event()
    tasks = []; thread = None; pipe = None; stdin_transport = None
    transcripts = []; events = []; started = time.monotonic()
    report = dict(status='starting', raw_audio_saved=False, local_stt_used=False,
                  separate_text_pipeline_used=False, phone_flash_writes=False,
                  physical_duplex_confirmed=False,
                  input_gain=args.input_gain, output_gain=args.output_gain,
                  device_output_volume=args.device_output_volume)
    report['agent_mode'] = args.agent_mode
    report['custom_prompt_enabled'] = bool(custom_prompt.strip())
    report['agent_cwd'] = str(args.agent_cwd) if args.agent_mode else None
    report['tool_events'] = []

    def trace(event, **metadata):
        row = dict(seconds=round(time.monotonic() - started, 3), event=event, **metadata)
        if len(events) < 2000:
            events.append(row)
        return row

    def server_received(event):
        method = event.get('method', '')
        if method in ('turn/started', 'turn/completed', 'item/started', 'item/completed',
                      'thread/realtime/itemAdded') or method.endswith('/requestApproval'):
            params = event.get('params', {})
            item, turn = params.get('item'), params.get('turn')
            item = item if isinstance(item, dict) else {}
            turn = turn if isinstance(turn, dict) else {}
            # Metadata only: no SDP, raw audio, tool arguments or reasoning text.
            trace('received:' + method, turn_id=params.get('turnId') or turn.get('id'),
                  item_id=item.get('id'), kind=item.get('type'))
        event['_received_monotonic'] = time.monotonic()

    app.observer = server_received

    @pc.on('connectionstatechange')
    async def state_changed():
        trace('webrtc:' + pc.connectionState)
        if pc.connectionState == 'connected': connected.set()
        if pc.connectionState in ('closed', 'failed', 'disconnected'): stopped.set()

    @dc.on('message')
    def data_message(data):
        try: obj = json.loads(data)
        except (TypeError, ValueError): return
        if not isinstance(obj, dict): return
        kind = obj.get('type', 'unknown'); timing = trace('dc:' + str(kind))
        if agent and kind == 'delegation.created':
            emit('agent_delegation', seconds=timing['seconds'])
        # Only explicit audio-clear events, never guess from turn.created.
        # Current Codex v3 may use other event names: barge-in remains unverified.
        if pipe and kind in ('input_audio_buffer.speech_started', 'output_audio_buffer.cleared'):
            pipe.interrupt()

    @pc.on('track')
    def remote_track(remote):
        async def receive():
            stage = 'network_receive'
            try:
                while True:
                    stage = 'network_receive'
                    frame = await remote.recv()
                    if pipe and pipe.started.is_set() and not pipe.ended.is_set():
                        stage = 'playback_enqueue'
                        await pipe.receive(frame)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                report['remote_audio_error'] = str(exc)
                report['remote_audio_error_type'] = type(exc).__name__
                report['remote_audio_error_stage'] = stage
                report['status'] = 'remote_audio_failed'
                emit('remote_audio_failed', stage=stage, error_type=type(exc).__name__, detail=str(exc))
                stopped.set()
        tasks.append(asyncio.create_task(receive()))

    async def watch_events():
        while True:
            event = await app.events.get(); method = event['method']
            timing = trace(method, queue_ms=round(1000 * max(0, time.monotonic() -
                          event.get('_received_monotonic', time.monotonic())), 2))
            visible = activity(event) if agent else None
            if visible:
                visible['seconds'] = timing['seconds']
                emit(**visible)
                if visible['event'] in ('agent_activity', 'agent_turn_started', 'agent_turn_complete', 'agent_error') and len(report['tool_events']) < 500:
                    report['tool_events'].append(visible)
            if method == 'thread/realtime/transcript/done': transcripts.append(event['params'])
            if method in ('thread/realtime/error', 'thread/realtime/closed', 'client/closed'):
                report['backend_end_event'] = method
                # Preserve why the transport stopped, not just the terminal
                # event name. Never include tool payloads or SDP in this event.
                params = event.get('params', {})
                detail = {k: str(params[k])[:1000] for k in ('message', 'error_type', 'reason') if k in params}
                report['backend_end_detail'] = detail
                emit('voice_backend_ended', method=method, **detail)
                stopped.set(); return

    try:
        await app.call('initialize', dict(clientInfo=dict(name='w300_live_audio', version='1.0'), capabilities=dict(experimentalApi=True)))
        await app.send(dict(method='initialized', params={}))
        settings = thread_settings(args.agent_cwd, custom_prompt) if agent else dict(
            cwd=str(ROOT / 'build/voice/runtime'), ephemeral=True, sandbox='read-only', approvalPolicy='never',
            baseInstructions='Voice conversation test. No tools or actions.',
            config={'web_search': 'disabled'}, environments=[])
        if agent:
            model, effort = choose_model(await app.call('model/list', dict(includeHidden=False)))
            settings['model'] = model
            if effort: settings['config'] = dict(model_reasoning_effort=effort)
            report['agent_model'] = model
            report['agent_reasoning_effort'] = effort
        result = await app.call('thread/start', settings)
        thread = result['thread']['id']
        await pc.setLocalDescription(await pc.createOffer())
        instructions = 'Ты голосовой собеседник. Дослушивай реплику целиком, не угадывай ещё не сказанные слова. Если пользователь перебивает, прекрати прежний ответ и слушай. Говори естественно по-русски, коротко, одной-двумя фразами. Не используй инструменты. Не говори до вопроса пользователя.'
        if agent:
            instructions = prompt_with_preferences(VOICE_INSTRUCTIONS, custom_prompt)
            emit('agent_thread', thread_id=thread, cwd=settings['cwd'], sandbox=settings['sandbox'], model=result.get('model'))
        await app.call('thread/realtime/start', dict(
            threadId=thread, outputModality='audio', transport=dict(type='webrtc', sdp=pc.localDescription.sdp),
            voice='cove', version='v3', model='gpt-live-1-codex', includeStartupContext=bool(agent),
            clientManagedHandoffs=False, initialItems=[dict(role='developer', text=instructions)], prompt=instructions))
        while True:
            event = await asyncio.wait_for(app.events.get(), 30)
            if event['method'] in ('thread/realtime/error', 'client/closed'):
                raise RuntimeError(event['method'])
            if event['method'] == 'thread/realtime/sdp':
                await pc.setRemoteDescription(RTCSessionDescription(event['params']['sdp'], 'answer')); break
        await asyncio.wait_for(connected.wait(), 25)
        tasks.append(asyncio.create_task(watch_events()))
        emit('network_ready', microphone_open=False)
        if args.network_check:
            if args.agent_test_text:
                await app.call('thread/realtime/appendText',dict(threadId=thread,role='user',text=args.agent_test_text))
            if args.agent_test_wav:
                with wave.open(str(args.agent_test_wav), 'rb') as source:
                    if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (24000, 1, 2):
                        raise ValueError('Synthetic probe must be mono 24 kHz s16 WAV')
                    raw = source.readframes(24000 * 30 + 1)
                if len(raw) > 24000 * 2 * 30: raise ValueError('Synthetic probe exceeds 30 seconds')
                began = time.monotonic()
                for offset in range(0, len(raw), track.BYTES):
                    await asyncio.sleep(max(0, began + offset / 48000 - time.monotonic()))
                    track.feed(raw[offset:offset+track.BYTES].ljust(track.BYTES,b'\0'))
                report['synthetic_probe_sent'] = True
            if args.network_observe_seconds:
                try:
                    await asyncio.wait_for(stopped.wait(), args.network_observe_seconds)
                except asyncio.TimeoutError:
                    pass
            report['status'] = 'network_ended_without_audio' if stopped.is_set() else 'network_ready_without_audio'
            return
        if args.control_stdin:
            reader = asyncio.StreamReader(limit=65536)
            stdin_transport, _ = await asyncio.get_running_loop().connect_read_pipe(
                lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
            if not await asyncio.wait_for(wait_audio_start(reader, agent, app), 90):
                report['status'] = 'cancelled_before_audio'
                return
            tasks.append(asyncio.create_task(watch_control(reader, stopped, released, agent, app)))
        if stopped.is_set(): raise RuntimeError('Realtime connection ended before audio start')
        duration = ['--until-stopped'] if args.until_stopped else ['--seconds', str(args.seconds)]
        pipe = LiveAudioPipe(track, [str(ROOT / 'build/bluetooth/w300-audio-stream'),
            *duration, '--input-gain', str(args.input_gain),
            '--output-gain', str(args.output_gain),
            '--device-output-volume', str(args.device_output_volume)], cwd=ROOT)
        await pipe.start()
        emit('audio_ready', maximum_seconds=None if args.until_stopped else args.seconds)
        end_audio = asyncio.create_task(pipe.ended.wait()); end_session = asyncio.create_task(stopped.wait())
        tasks.extend([end_audio, end_session])
        await asyncio.wait({end_audio, end_session}, timeout=None if args.until_stopped else args.seconds + 1, return_when=asyncio.FIRST_COMPLETED)
        if pipe.error: raise RuntimeError(pipe.error)
        report['status'] = 'remote_audio_failed' if 'remote_audio_error' in report else 'live_transport_ended'
    except BaseException as exc:
        report.update(status='failed', error=str(exc)); raise
    finally:
        # End speech first, but allow the parent to preserve SCO until native
        # DSP/route restoration is confirmed. No mic frames reach WebRTC while
        # held. Parent EOF/device loss still releases the endpoint.
        if pipe and args.hold_audio_until_release and pipe.started.is_set() and not pipe.ended.is_set():
            pipe.suspend()
            emit('audio_held_for_cleanup', microphone_forwarded=False)
            await wait_audio_release(pipe, released)
        if pipe:
            await pipe.close(); report['audio'] = pipe.report()
            if pipe.error or pipe.process.returncode:
                report.update(status='failed', error=pipe.error or 'CoreAudio exited unsuccessfully')
        track.clear(); track.stop()
        if thread:
            if agent:
                try: await agent.cancel_all(app)
                except Exception: pass
            try: await asyncio.wait_for(app.call('thread/realtime/stop', dict(threadId=thread)), 5)
            except Exception: pass
        for task in tasks: task.cancel()
        await pc.close(); await asyncio.gather(*tasks, return_exceptions=True)
        app.task.cancel(); await asyncio.gather(app.task, return_exceptions=True)
        if stdin_transport: stdin_transport.close()
        if process.returncode is None: process.terminate()
        try: await asyncio.wait_for(process.wait(), 5)
        except asyncio.TimeoutError: process.kill(); await process.wait()
        log.close()
        report.update(transcripts=transcripts, events=events, elapsed_seconds=time.monotonic() - started)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        emit('session_finished', status=report['status'], report=str(report_path))


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument('--seconds', type=int, default=20, choices=range(1, 601))
    duration.add_argument('--until-stopped', action='store_true', help='Run until stdin stop/EOF, audio device loss or backend closure; requires --control-stdin')
    parser.add_argument('--input-gain', type=float, default=20)
    parser.add_argument('--output-gain', type=float, default=.75,
                        help='Reply amplitude, 0..1; default .75 (+9.5 dB over the initial .25 test level)')
    parser.add_argument('--device-output-volume', type=float, default=.85,
                        help='Paired W300 CoreAudio output volume, 0..1; input volume and default devices are not changed')
    parser.add_argument('--control-stdin', action='store_true')
    parser.add_argument('--hold-audio-until-release', action='store_true', help='Silence/discard speech after stop or backend failure but hold SCO until parent release/EOF or device loss')
    parser.add_argument('--network-check', action='store_true', help='Connect and close WebRTC without opening any audio device')
    parser.add_argument('--network-observe-seconds', type=int, default=0, choices=range(61))
    parser.add_argument('--auto-approve-tools', action='store_true')
    parser.add_argument('--agent-mode', action='store_true')
    parser.add_argument('--agent-cwd', type=Path, default=ROOT)
    parser.add_argument('--agent-test-text', help='Network-only agent integration probe, no microphone')
    parser.add_argument('--agent-test-wav', type=Path, help='Network-only synthetic speech probe, no microphone')
    args=parser.parse_args(argv)
    if (args.agent_test_text or args.agent_test_wav) and not (args.network_check and args.agent_mode):
        parser.error('--agent-test-text requires --network-check --agent-mode')
    if not 0 <= args.output_gain <= 1:
        parser.error('--output-gain must be between 0 and 1')
    if not 0 <= args.device_output_volume <= 1:
        parser.error('--device-output-volume must be between 0 and 1')
    if args.network_observe_seconds and not args.network_check:
        parser.error('--network-observe-seconds requires --network-check')
    if args.until_stopped and not args.control_stdin:parser.error('--until-stopped requires --control-stdin')
    if args.hold_audio_until_release and not (args.until_stopped and args.control_stdin):
        parser.error('--hold-audio-until-release requires --until-stopped and --control-stdin')
    return args

if __name__ == '__main__':
    asyncio.run(run(arguments()))
