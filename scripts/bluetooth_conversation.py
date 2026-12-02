"""Bluetooth-only Codex call supervisor. No USB, OBEX, or flash operations.

Run explicitly with --run. Native code is prepared on opening the resident
screen. Normal release waits for native cleanup proof. Uncertain cleanup retains the
endpoint until proof, device loss or explicit bounded user shutdown; an unproved
shutdown requires a handset restart and never retries a native mutation.
"""
import argparse
from collections import deque
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import queue
import select
import signal
import subprocess
import sys
import threading
import time

from bluetooth_ram_transport import BluetoothRamSerial, AtCommandRejected
from conversation_ram_host import Bundle, ConversationHost, ScreenStateChanged
from ram_loader_host import ROOT, RamPhone
from system_hfp_gateway import SystemHfpGateway
from voice_agent import validate_agent_prompt


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), ensure_ascii=False), flush=True)


# REARM_HF=13 and REARM_DSP=14 are startup, not cleanup. Phase values
# are not a monotonic lifecycle ordering across repeated calls.
STOPPING_PHASES = frozenset(range(7, 13))
STOPPABLE_PHASES = frozenset(range(7)) | {13, 14}


def wait_for_start(stream, stopping):
    """Wait for one complete command, remaining cancellable on idle/partial stdin."""
    pending = bytearray()
    while not stopping.is_set():
        readable, _, _ = select.select([stream], [], [], .1)
        if not readable:
            continue
        chunk = os.read(stream.fileno(), 256)
        if not chunk:
            return False
        pending.extend(chunk)
        if b'\n' in pending:
            return not stopping.is_set() and pending.split(b'\n', 1)[0].strip() == b'start'
        if len(pending) > 256:
            return False
    return False


def reconnect_idle(control, previous, stopping, *, serial_factory=BluetoothRamSerial,
                   phone_factory=RamPhone, notify=emit):
    """Reconnect a read-only idle poll; never recover an ambiguous call/upload.

    This is only called outside provisioning and CallRunner. Re-identification
    is mandatory; retained package/session ownership is discarded by the caller.
    Malformed replies and firmware/identity rejection remain terminal.
    """
    if previous is not None and not previous.cleanup_verified:
        raise RuntimeError('Idle reconnect requires verified native cleanup')
    control.close()
    while not stopping.is_set():
        candidate = None
        try:
            candidate = serial_factory(ready_timeout=30)
            phone = phone_factory(candidate)
            phone.identify()
            if stopping.is_set():
                candidate.close()
                return None
            notify('idle_control_reconnected', audio_started=False,
                   loader_version=phone.version, previous_ownership_discarded=True)
            return candidate, phone
        except (OSError, EOFError) as exc:
            if candidate is not None:
                candidate.close()
            notify('waiting_for_phone', audio_started=False, detail=str(exc))
            if stopping.wait(5):
                return None
        except BaseException:
            if candidate is not None:
                candidate.close()
            raise
    return None


class VoiceProcess:
    def __init__(self, output, *, agent_cwd=None, auto_approve_tools=False, agent_prompt=''):
        self.events = queue.Queue(maxsize=128)
        self.history = deque(maxlen=256)
        self.seen = set()
        self.sent = set()
        self.log = (output / 'voice-client.log').open('w')
        self.write_lock = threading.Lock()
        extra = ['--agent-mode', '--agent-cwd', str(agent_cwd)] if agent_cwd else []
        if agent_cwd and auto_approve_tools: extra.append('--auto-approve-tools')
        environment = os.environ.copy()
        environment['W300_AGENT_PROMPT'] = validate_agent_prompt(agent_prompt)
        self.process = subprocess.Popen([
            sys.executable, str(ROOT / 'scripts/codex_live_audio.py'),
            '--control-stdin', '--until-stopped', '--hold-audio-until-release',
            '--output', str(output), *extra], cwd=ROOT, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.log, text=True, bufsize=1, start_new_session=True, env=environment)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
                if event.get('event', '').startswith('agent_'):
                    emit(**event)
                self.events.put(event, timeout=1)
            except (ValueError, queue.Full):
                # No reconnect/restart; parent will observe a child failure.
                return

    def poll(self):
        while True:
            try: event = self.events.get_nowait()
            except queue.Empty: break
            self.history.append(event)
            self.seen.add(event.get('event'))
        return set(self.seen)

    def wait(self, event, timeout, cancelled=lambda: False):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cancelled(): raise InterruptedError("Voice preparation cancelled")
            if event in self.poll(): return
            if self.process.poll() is not None:
                raise RuntimeError('Voice process ended before ' + event)
            time.sleep(.05)
        raise TimeoutError('Voice process did not report ' + event)

    def command(self, command):
        if command not in ('start', 'stop', 'release'):
            raise ValueError('Unknown voice command')
        if command in self.sent: return
        self.sent.add(command)
        if self.process.poll() is not None: return
        try:
            with self.write_lock:
                self.process.stdin.write(command + '\n'); self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            # A child may exit between poll() and write(). Do not turn an
            # already-ended child into a forced native endpoint release.
            pass

    def agent_response(self, response):
        if self.process.poll() is not None:
            raise RuntimeError('Agent session has ended')
        with self.write_lock:
            self.process.stdin.write(json.dumps(response) + '\n'); self.process.stdin.flush()

    def finished(self):
        self.poll()
        return self.process.poll() is not None

    def reap(self):
        # Only called after native cleanup, or before native START was attempted.
        self.command('release')
        try: self.process.stdin.close()
        except (BrokenPipeError, OSError): pass
        try: self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            # This child owns a fresh process group, including its app-server
            # and CoreAudio pipe. Never leave those descendants orphaned.
            try: os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError: pass
            try: self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try: os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                self.process.wait()
        self.reader.join(timeout=1)
        self.process.stdout.close(); self.log.close()


class CleanupHeld(RuntimeError):
    """Retain ownership for recovery or a bounded explicit user shutdown."""


class PhoneRecoveryRequired(RuntimeError):
    """Mac resources closed by user request; handset cleanup remains unproved."""


class DesktopControl:
    """JSON stdin control; never owns or force-kills the native audio lease."""
    def __init__(self, stopping, auto_approve_tools=False, agent_prompt=''):
        self.stopping = stopping
        self.settings_lock = threading.Lock()
        self.auto_approve_tools = auto_approve_tools
        self.agent_prompt = validate_agent_prompt(agent_prompt)
        self.end_call = threading.Event()
        self.voice = None
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def create_voice(self, output, agent_cwd):
        # Serialize startup with preference changes so the next call cannot miss a toggle.
        with self.settings_lock:
            self.voice = VoiceProcess(output, agent_cwd=agent_cwd,
                                      auto_approve_tools=self.auto_approve_tools, agent_prompt=self.agent_prompt)
            return self.voice

    def set_agent_prompt(self, prompt):
        value = validate_agent_prompt(prompt)
        with self.settings_lock:
            self.agent_prompt = value
        emit('agent_prompt_updated', applies_to='next_call', custom=bool(value.strip()))

    def set_auto_approve(self, enabled):
        if type(enabled) is not bool: raise ValueError('Expected boolean auto approval setting')
        with self.settings_lock:
            self.auto_approve_tools = enabled
            if self.voice and self.voice.process.poll() is None:
                self.voice.agent_response(dict(command='set_auto_approve_tools', enabled=enabled))
        emit('agent_approval_mode', enabled=enabled)

    def read(self):
        try:
            for line in sys.stdin:
                try:
                    if len(line) > 65536: raise ValueError('Command too large')
                    obj = json.loads(line)
                    if not isinstance(obj, dict): raise ValueError('Expected command object')
                    if obj.get('command') == 'disconnect':
                        self.stopping.set()
                    elif obj.get('command') == 'end_call':
                        self.end_call.set()
                    elif obj.get('command') == 'set_auto_approve_tools':
                        self.set_auto_approve(obj.get('enabled'))
                    elif obj.get('command') == 'set_agent_prompt':
                        self.set_agent_prompt(obj.get('prompt'))
                    elif obj.get('command') == 'agent_response' and self.voice:
                        self.voice.agent_response(obj)
                    else:
                        raise ValueError('No matching active command/session')
                except (ValueError, TypeError, OSError, RuntimeError) as exc:
                    emit('desktop_command_error', detail=str(exc))
        finally:
            self.stopping.set()


def endpoint_available():
    result = subprocess.run([str(ROOT / 'build/bluetooth/w300-coreaudio-probe')],
                            cwd=ROOT, capture_output=True, text=True, timeout=4)
    if result.returncode in (0, 3): return result.returncode == 0
    raise RuntimeError('CoreAudio endpoint inventory failed')


class CallRunner:
    def __init__(self, host, control, voice, *, endpoint=endpoint_available,
                 clock=time.monotonic, sleep=time.sleep, stop_requested=lambda: False,
                 maximum_seconds=None, notify=emit):
        self.host, self.control, self.voice = host, control, voice
        self.endpoint, self.clock, self.sleep = endpoint, clock, sleep
        self.stop_requested, self.maximum_seconds, self.notify = stop_requested, maximum_seconds, notify
        self.gateway_started = False
        self.audio_started = False
        self.speech_stopped = False
        self.voice_released = False
        self.gateway_close_requested = False
        self.cleanup_observation = None
        self.live_at = None
        self.last_phase = None
        self.last_phone_status = None
        self.last_gateway_status = None
        self.diagnostic_phase = None
        self.report = dict(status='starting', Bluetooth_only=True, USB_used=False,
                           flash_writes=False, raw_audio_saved=False, native_cleanup_verified=False)

    def stop_speech(self):
        if not self.speech_stopped:
            self.speech_stopped = True
            self.voice.command('stop')

    def gateway_status(self, action):
        status = self.control.gateway(action)
        self.report['last_gateway_status'] = status
        if status != self.last_gateway_status:
            self.notify('gateway_status', **status)
            self.last_gateway_status = status.copy()
        return status

    def capture_stop_diagnostics(self):
        """Capture the frozen first trigger even if STOP_DSP was too brief to poll."""
        if not hasattr(self.host, 'stop_diagnostics') or self.report.get('stop_snapshots'):
            return
        stop = self.host.stop_diagnostics()
        self.report.setdefault('stop_snapshots', []).append(stop)
        self.notify('stop_snapshot', snapshot=stop)
        if hasattr(self.host, 'dsp_diagnostics') and not self.report.get('dsp_snapshots'):
            dsp = self.host.dsp_diagnostics()
            self.report.setdefault('dsp_snapshots', []).append(dsp)
            self.notify('dsp_snapshot', snapshot=dsp)
        paths = self.host.stop_paths()
        self.report.setdefault('stop_path_records', []).append(paths)
        self.notify('stop_path_records', records=paths)
        identity = self.host.stock_audio_process()
        self.report['stock_audio_process'] = identity
        self.notify('stock_audio_process', identity=identity)

    def release(self, observation):
        self.stop_speech()
        self.report['native_cleanup_verified'] = True
        self.report['last_phone_observation'] = observation
        self.cleanup_observation = observation
        if observation['screen_open']:
            try:
                self.capture_stop_diagnostics()
            except (RuntimeError, ValueError, OSError) as exc:
                # Cleanup is already proved. A diagnostic read must not prevent
                # release or cause a repeat of any native operation.
                self.report['stop_diagnostics_read_error'] = str(exc)
        if observation['screen_open'] and hasattr(self.host,'shared_diagnostics'):
            try:
                self.report['shared_audio']=self.host.shared_diagnostics()
                self.notify('shared_audio',snapshot=self.report['shared_audio'])
            except (RuntimeError,ValueError,OSError) as exc:
                self.report['shared_audio_read_error']=str(exc)
        # CONV_DONE/closed READY proof precedes every endpoint release.
        if not self.voice_released:
            self.voice.command('release'); self.voice.reap()
            self.voice_released = True
        if self.gateway_started:
            if not self.gateway_close_requested:
                self.gateway_close_requested = True
                state = self.gateway_status('close')
            else:
                state = self.gateway_status('status')
            end = self.clock() + 45
            while state['phase'] != 'closed':
                if self.clock() >= end:
                    self.report['status'] = 'mac_cleanup_held'
                    self.report['last_gateway_status'] = state
                    raise CleanupHeld('Mac gateway close pending; keep control app alive')
                self.sleep(.2); state = self.gateway_status('status')
        if observation['screen_open']:
            self.host.release()
        self.report['audio_started'] = self.audio_started
        self.report['voice_call_reached'] = self.live_at is not None
        self.report['needs_phone_restart'] = self.live_at is None and any(
            item.get('sample_0') == 4 and item.get('monitor_writes', 0) == 0
            for item in self.report.get('dsp_snapshots', []))
        self.report['status'] = ('connection_timed_out' if self.report.get('startup_timeout') else
                                 'call_ended' if self.live_at is not None else
                                 'call_setup_failed' if self.audio_started else 'cancelled_before_audio')
        return self.report

    def run(self):
        try:
            self.voice.wait('network_ready', 45, cancelled=self.stop_requested)
            if self.stop_requested(): raise InterruptedError('Call cancelled before native start')
        except InterruptedError:
            self.stop_speech(); self.voice.reap(); self.voice_released = True
            self.host.cleanup_verified = True  # No native START was sent in this session.
            self.report.update(status='cancelled_before_audio', native_cleanup_verified=True,
                               audio_started=False, voice_call_reached=False, needs_phone_restart=False)
            return self.report
        try:
            self.host.start()
            started = self.clock()
            stopping = False
            stopping_since = None
            while True:
                observation = self.host.termination()
                status = observation.get('status', {})
                self.report['last_phone_observation'] = observation
                if status != self.last_phone_status:
                    self.notify('phone_status', **status)
                    self.last_phone_status = status.copy()
                if observation['native_cleanup_verified']:
                    return self.release(observation)
                phase = 13 if observation.get('restart_pending') else status.get('phase')
                if phase in STOPPING_PHASES:
                    self.stop_speech()
                if (hasattr(self.host,'path_diagnostics') and
                        (phase == 6 or phase in STOPPING_PHASES) and phase!=self.diagnostic_phase):
                    self.diagnostic_phase=phase
                    path=self.host.path_diagnostics()
                    self.report.setdefault('path_snapshots',[]).append(path)
                    self.notify('path_snapshot',snapshot=path)
                    if phase in (6,12) and hasattr(self.host,'route_diagnostics'):
                        try:
                            route=self.host.route_diagnostics()
                            if route is not None:self.report.setdefault('route_snapshots',[]).append(route)
                        except (ScreenStateChanged,AtCommandRejected) as exc:
                            # A read racing Back is not an audio failure. The
                            # next normal observation must still prove cleanup.
                            self.report.setdefault('route_read_errors',[]).append(str(exc))
                            self.sleep(.25);continue
                    if hasattr(self.host,'shared_diagnostics'):
                        shared=self.host.shared_diagnostics()
                        self.report['shared_audio']=shared
                        self.notify('shared_audio',snapshot=shared)
                    if phase in STOPPING_PHASES:
                        dsp=self.host.dsp_diagnostics()
                        self.report.setdefault('dsp_snapshots',[]).append(dsp)
                        self.notify('dsp_snapshot',snapshot=dsp)
                        self.capture_stop_diagnostics()
                if phase != self.last_phase:
                    self.notify('phone_phase', phase=phase, screen_open=observation['screen_open'])
                    self.last_phase = phase
                events = self.voice.poll()
                if phase == 6 and self.live_at is None:
                    self.live_at = self.clock(); self.notify('voice_call_active')
                causes = []
                if phase in STOPPING_PHASES: causes.append('native_stopping')
                if not observation['screen_open']: causes.append('phone_screen_closed')
                if status.get('stopping'): causes.append('screen_stop_requested')
                if self.stop_requested(): causes.append('desktop_stop_requested')
                if 'voice_backend_ended' in events: causes.append('voice_backend_ended')
                if 'audio_held_for_cleanup' in events: causes.append('voice_audio_stopped')
                if self.voice.finished(): causes.append('voice_process_exited')
                stopping |= bool(causes)
                if self.live_at is None and self.clock() - started > 90:
                    self.report['startup_timeout'] = True; stopping = True; causes.append('startup_timeout')
                if self.maximum_seconds is not None and self.live_at is not None and self.clock() - self.live_at >= self.maximum_seconds:
                    stopping = True; causes.append('duration_limit')
                if causes and 'stop_trigger' not in self.report:
                    trigger = dict(causes=causes, phase=phase,
                                   seconds_since_native_start=round(self.clock()-started,3))
                    self.report['stop_trigger'] = trigger
                    self.notify('call_stop_trigger', **trigger)
                if stopping:
                    if stopping_since is None: stopping_since = self.clock()
                    self.stop_speech()
                    if self.clock() - stopping_since >= 15:
                        raise CleanupHeld('Native cleanup did not complete within 15 seconds')
                    if observation['screen_open'] and phase in STOPPABLE_PHASES and not self.host.stop_attempted:
                        self.host.stop()
                    if phase == 12:
                        raise CleanupHeld('Phone pinned native cleanup; audio endpoint retained')
                    self.sleep(.25); continue
                if not self.gateway_started and status.get('service_phase') == 3:
                    self.gateway_started = True
                    gateway = self.gateway_status('start')
                    if gateway.get('accepted') is not True:
                        raise RuntimeError('Gateway start rejected')
                elif self.gateway_started:
                    gateway = self.gateway_status('status')
                    if gateway['phase'] in ('failed', 'disconnected', 'closed'):
                        raise RuntimeError('Gateway ended during call setup/session: ' + str(gateway))
                    if (not self.audio_started and (gateway.get('record_checked') or gateway.get('native_service_verified')) and
                            status.get('hf_phase') == 5 and self.endpoint()):
                        self.audio_started = True
                        self.voice.command('start'); self.voice.wait('audio_ready', 8)
                self.sleep(.25)
        except BaseException as exc:
            if self.report['native_cleanup_verified']:
                raise
            self.report.update(status='cleanup_held', error=str(exc))
            self.stop_speech()
            # A failure is not proof that START/STOP did not execute. No
            # blanket stop/restart or endpoint release in an exception handler.
            raise CleanupHeld(str(exc)) from exc

    def abandon_for_shutdown(self):
        """Honor an explicit stop without claiming the handset was restored.

        Only Mac-owned processes are released. No new native mutation, firmware
        replacement or automatic retry is allowed on this exit path.
        """
        self.stop_speech()
        self.report.update(status='phone_restart_required', needs_phone_restart=not self.report['native_cleanup_verified'],
                           voice_call_reached=self.live_at is not None,
                           audio_started=self.audio_started, shutdown_requested=True)
        if not self.voice_released:
            self.voice.reap(); self.voice_released = True
        self.report['mac_audio_released'] = True
        if self.report['native_cleanup_verified']:
            if self.cleanup_observation and self.cleanup_observation['screen_open']:
                self.host.release()
            self.report['status'] = 'mac_disconnect_unconfirmed'
            raise PhoneRecoveryRequired('Аудиотракт телефона восстановлен; ожидание отключения Mac прекращено по вашей команде.')
        raise PhoneRecoveryRequired('Аудиотракт телефона не восстановлен. Выключите W300i, выньте аккумулятор на 10 секунд и включите снова.')

    def await_cleanup(self):
        """Observe late cleanup; explicit user stop has a bounded grace period."""
        self.stop_speech()
        requested_at = None
        while True:
            if self.stop_requested():
                if requested_at is None: requested_at = self.clock()
                if self.clock() - requested_at >= 10:
                    self.abandon_for_shutdown()
            if self.report['native_cleanup_verified']:
                try:
                    return self.release(self.cleanup_observation)
                except CleanupHeld:
                    self.sleep(1)
                    continue
            try:
                observation = self.host.termination()
                if observation['native_cleanup_verified']:
                    return self.release(observation)
                status = observation.get('status', {})
                phase = 13 if observation.get('restart_pending') else status.get('phase')
                if (observation['screen_open'] and phase in STOPPABLE_PHASES and
                        not self.host.failed and not self.host.stop_attempted):
                    self.host.stop()  # A new STOP, never a retry of failed START/STOP.
            except (RuntimeError, ValueError, OSError):
                pass
            if self.voice.finished() and self.audio_started:
                self.report['audio_child_already_ended'] = True
                self.abandon_for_shutdown()
            self.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Connect to paired W300 and supervise calls')
    parser.add_argument('--once', action='store_true', help='Exit after one call')
    parser.add_argument('--system-gateway', action='store_true',help='Use verified macOS HFP discovery with owned idle reconnect')
    parser.add_argument('--wait-for-start', action='store_true',
                        help='First call only: prepare silently, then require start on stdin')
    parser.add_argument('--maximum-seconds', type=int, help='Optional first hardware trial limit; normal calls end with Back')
    parser.add_argument('--desktop-control', action='store_true', help='JSON stdin control from the menu-bar app')
    parser.add_argument('--auto-approve-tools', action='store_true')
    parser.add_argument('--agent-mode', action='store_true')
    parser.add_argument('--agent-cwd', type=Path, default=ROOT)
    args = parser.parse_args()
    if args.desktop_control and args.wait_for_start:
        parser.error('--desktop-control cannot share stdin with --wait-for-start')
    if args.agent_mode and not args.desktop_control:
        parser.error('--agent-mode requires desktop approval UI')
    if args.maximum_seconds is not None and not 1 <= args.maximum_seconds <= 600:
        parser.error('--maximum-seconds must be 1..600')
    bundle = Bundle.load()
    if not args.run:
        emit('bundle_verified', hardware_access=False, screen_tag=bundle.screen.tag); return
    os.umask(0o077)
    directory = ROOT / 'build/voice/bluetooth-calls'; directory.mkdir(parents=True, exist_ok=True)
    lock = (directory / 'supervisor.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise SystemExit('W300 Codex уже запущен. Используйте существующее окно клиента.')
    stopping = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    desktop = DesktopControl(stopping, args.auto_approve_tools, os.environ.get('W300_AGENT_PROMPT','')) if args.desktop_control else None
    try:
        control = BluetoothRamSerial(cancelled=stopping.is_set)
    except InterruptedError:
        emit('connection_cancelled', audio_started=False)
        lock.close(); return
    control.cancelled = lambda: False
    phone = RamPhone(control)
    last_sid = None; previous = None; first_start_confirmed = False
    try:
        phone.identify()
        emit('control_ready', transport='Bluetooth RFCOMM', loader_version=phone.version,
             audio_started=False)
        while not stopping.is_set():
            try:
                state = phone.state()
            except (OSError, EOFError):
                # This poll occurs only before preparation or after run/release
                # returned with native + Mac cleanup. Never retry mutations.
                replacement = reconnect_idle(control, previous, stopping)
                if replacement is None:
                    break
                control, phone = replacement
                last_sid = None; previous = None
                continue
            if not state or not state['open'] or state['sid'] == last_sid:
                time.sleep(1); continue
            if phone.version == 4 and state['mode'] == 4:
                if state['error']:
                    raise RuntimeError('Installed Codex files could not be verified on the phone')
                time.sleep(.2); continue
            if state['mode'] not in (0, 1):
                raise RuntimeError('A foreign RAM module is active; refusing replacement')
            last_sid = state['sid']
            if desktop: desktop.end_call.clear()
            host = ConversationHost(phone, bundle)
            if previous is not None and host.resume(previous):
                emit('reusing_verified_phone_app', sid=last_sid)
            else:
                emit('preparing_phone', sid=last_sid, local_app=phone.version == 4)
                host.prepare()
            if stopping.is_set() or (desktop and desktop.end_call.is_set()): break
            if args.wait_for_start and not first_start_confirmed:
                emit('ready_to_start', audio_started=False, microphone_started=False,
                     instruction='Send start on stdin when the user is ready')
                if not wait_for_start(sys.stdin, stopping):
                    emit('cancelled_before_start', audio_started=False)
                    break
                first_start_confirmed=True
            output = directory / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            output.mkdir()
            voice = desktop.create_voice(output, args.agent_cwd) if args.agent_mode else VoiceProcess(output)
            if desktop:
                desktop.voice = voice
            gateway=SystemHfpGateway(host,control,output,endpoint=endpoint_available) if args.system_gateway else control
            runner = CallRunner(host, gateway, voice, stop_requested=lambda: stopping.is_set() or bool(desktop and desktop.end_call.is_set()),
                                maximum_seconds=args.maximum_seconds)
            try:
                runner.run()
            except CleanupHeld as exc:
                (output / 'supervisor-report.json').write_text(json.dumps(runner.report,indent=2,ensure_ascii=False)+'\n')
                emit('cleanup_held', detail=str(exc), endpoint_force_closed=False)
                try:
                    runner.await_cleanup()
                except PhoneRecoveryRequired as recovery:
                    emit('phone_restart_required' if runner.report.get('needs_phone_restart') else 'mac_disconnect_unconfirmed',
                         detail=str(recovery), report=str(output / 'supervisor-report.json'))
                    break
            except BaseException:
                if not host.start_attempted: voice.reap()
                raise
            finally:
                if args.system_gateway:
                    control,phone=gateway.control,gateway.phone
                runner.report['voice_events']=list(voice.history)
                (output / 'supervisor-report.json').write_text(json.dumps(runner.report, indent=2, ensure_ascii=False) + '\n')
            emit('call_finished', report=str(output / 'supervisor-report.json'),
                 status=runner.report['status'],
                 voice_call_reached=runner.report['voice_call_reached'],
                 needs_phone_restart=runner.report['needs_phone_restart'])
            if desktop: desktop.voice = None
            previous = host
            if args.once: break
    finally:
        control.close(); lock.close()


if __name__ == '__main__':
    main()
