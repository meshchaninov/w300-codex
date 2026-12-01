"""One bounded Bluetooth lifecycle check, silence out, microphone discarded.

No voice service, network client, audio recording, USB or flash writes.
Uses the same verified bundle, supervisor and ordered cleanup as live calls.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
import signal
import threading
from bluetooth_conversation import CallRunner, CleanupHeld, endpoint_available, emit
from bluetooth_ram_transport import BluetoothRamSerial
from conversation_ram_host import Bundle, ConversationHost
from local_audio_lease import LocalAudioLease
from ram_loader_host import ROOT, RamPhone
from system_hfp_gateway import SystemHfpGateway


class SilentVoice(LocalAudioLease):
    def __init__(self, output):
        super().__init__(output, [str(ROOT/'build/bluetooth/w300-audio-stream'),
            '--until-stopped', '--input-gain', '1', '--output-gain', '0',
            '--device-output-volume', '0.85'])
    def wait(self, event, timeout, cancelled=lambda: False):
        if cancelled(): raise InterruptedError('Local preparation cancelled')
        if event == 'network_ready':
            return  # Intentionally no remote service exists in this probe.
        return super().wait(event, timeout, cancelled=cancelled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--calls', type=int, default=1, choices=(1, 2, 3),
                        help='Independent short calls; continue only after a verified normal stop')
    parser.add_argument('--seconds', type=int, default=3,
                        help='Silent TALK duration per call, 1..180 seconds')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 180:
        parser.error('--seconds must be 1..180')
    bundle = Bundle.load()
    if not args.run:
        emit('local_probe_verified', hardware_access=False)
        return
    os.umask(0o077)
    root = ROOT / 'build/voice/bluetooth-calls'
    root.mkdir(parents=True, exist_ok=True)
    lock = (root / 'supervisor.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    stopped = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    output = root / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ-local')
    output.mkdir()
    control = BluetoothRamSerial()
    gateway = None
    try:
        phone = RamPhone(control)
        phone.identify()
        host = ConversationHost(phone, bundle)
        emit('local_preparing_phone', state=phone.state(), output=str(output),
             network_used=False, microphone_forwarded=False, recording=False)
        host.prepare()
        if stopped.is_set():
            emit('cancelled_before_local_probe')
            return
        for number in range(1, args.calls+1):
            call_output = output / f'call-{number:02d}'
            call_output.mkdir()
            voice = SilentVoice(call_output)
            gateway = SystemHfpGateway(host, control, call_output, endpoint=endpoint_available)
            runner = CallRunner(host, gateway, voice, maximum_seconds=args.seconds,
                                stop_requested=stopped.is_set)
            runner.report.update(local_probe=True, external_audio=False,
                                 recording=False, maximum_TALK_seconds=args.seconds)
            try:
                emit('local_probe_starting', call=number, microphone_forwarded=False, speaker_output='silence')
                runner.run()
            except CleanupHeld:
                (call_output / 'supervisor-report.json').write_text(json.dumps(runner.report, indent=2)+'\n')
                runner.await_cleanup()
            finally:
                runner.report['voice_events'] = list(voice.history)
                (call_output / 'supervisor-report.json').write_text(json.dumps(runner.report, indent=2)+'\n')
            emit('local_probe_finished', call=number, report=str(call_output / 'supervisor-report.json'),
                 voice_call_reached=runner.report.get('voice_call_reached'),
                 native_cleanup_verified=runner.report['native_cleanup_verified'])
            if number == args.calls or stopped.is_set() or not normal_local_stop(runner.report):
                break
            control, phone = gateway.control, gateway.phone
            following = ConversationHost(phone, bundle)
            if not following.resume(host, explicit_restart=True):
                raise RuntimeError('Cannot reuse verified idle screen; no upload/retry')
            host = following
    finally:
        (gateway.control if gateway else control).close()
        lock.close()


def normal_local_stop(report):
    """A failed or ambiguous call is never retried by the multi-call probe."""
    return (report.get('native_cleanup_verified') is True and
            report.get('voice_call_reached') is True and
            report.get('status') == 'call_ended' and
            (report.get('stop_snapshots') or [{}])[0].get('reason') == 1)


if __name__ == '__main__':
    main()
