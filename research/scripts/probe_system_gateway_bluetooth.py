"""Bounded system-gateway trial with Bluetooth-only control.

Uses the unchanged, already-permitted W300 Bluetooth app. No USB/flash/OBEX,
Default: no audio IO. --voice waits for explicit stdin 'start' before microphone.
No retry of native mutations or failed transport operations.
"""
import json,subprocess,time,sys,select
from datetime import datetime,timezone
from bluetooth_ram_transport import BluetoothRamSerial
from ram_loader_host import RamPhone,ROOT
from conversation_ram_host import Bundle,ConversationHost
from bluetooth_conversation import VoiceProcess
from local_audio_lease import LocalAudioLease

def wait_for_voice_start(host,voice,save,timeout=120):
    save('ready_for_user',microphone_started=False,instruction='Send start when ready; watch Codex voice call')
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        observation=host.termination();status=observation.get('status',{})
        if observation['native_cleanup_verified'] or not observation['screen_open'] or status.get('hf_phase')!=5:
            save('ready_state_lost',observation=observation)
            raise RuntimeError('Phone left ready HFP state before voice start')
        if voice.finished():raise RuntimeError('Voice backend ended before user start')
        if select.select([sys.stdin],[],[],.2)[0]:
            if sys.stdin.readline().strip()!='start':raise RuntimeError('Voice start cancelled')
            return
    raise TimeoutError('User start window ended; microphone not started')

def wait_for_prepared_start(host,voice,save,timeout=120):
    """Wait for the human before publishing the time-sensitive HFP service."""
    save('ready_for_user',microphone_started=False,bluetooth_audio_published=False,
         instruction='Send start when ready; HFP connection follows')
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        host.ready_for_start()
        if voice is not None and voice.finished():raise RuntimeError('Voice backend ended before user start')
        if select.select([sys.stdin],[],[],.2)[0]:
            if sys.stdin.readline().strip()!='start':raise RuntimeError('Voice start cancelled')
            return
    raise TimeoutError('User start window ended; microphone not started')

def observe_voice(host,voice,save,seconds=20,clock=time.monotonic,sleep=time.sleep):
    started=clock();live=None;last=None
    while True:
        observation=host.termination();status=observation.get('status',{})
        if observation!=last:save('phone',observation=observation);last=observation
        if observation['native_cleanup_verified'] or not observation['screen_open']:return
        if status.get('phase')==6 and live is None:
            live=clock();save('voice_call_active')
            save('path_at_TALK',atomic=False,status=host.path_diagnostics())
        if live is not None and clock()-live>=seconds:return
        if live is None and clock()-started>=15:raise TimeoutError('Native audio did not reach TALK')
        if voice.finished() or 'audio_held_for_cleanup' in voice.poll():return
        if status.get('phase') in range(7,13):
            save('dsp_cached_diagnostics',atomic=False,status=host.dsp_diagnostics())
            save('path_at_stop',atomic=False,status=host.path_diagnostics())
            save('first_stop_trigger',status=host.stop_diagnostics())
            return
        sleep(.25)

def main():
    out=ROOT/'build/voice/bluetooth-calls'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-system')
    out.mkdir(mode=0o700);report=dict(audio_started=False,USB_used=False,flash_writes=False,events=[])
    began=time.monotonic()
    def save(event,**fields):
        row=dict(event=event,seconds=round(time.monotonic()-began,3),**fields);report['events'].append(row)
        (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(row),flush=True)
    c=BluetoothRamSerial();p=RamPhone(c);h=ConversationHost(p,Bundle.load());helper=None;voice=None
    fresh='--fresh-link' in sys.argv
    wants_voice='--voice' in sys.argv
    local_audio='--local-audio' in sys.argv
    if wants_voice and local_audio:raise ValueError('Choose voice or local audio')
    wants_audio=wants_voice or local_audio
    identity=None;detached_at=None;reconnect_attempted=False
    def recover_control():
        nonlocal c,p,reconnect_attempted
        if reconnect_attempted:raise RuntimeError('Control reconnect already attempted; no retry')
        reconnect_attempted=True
        if identity is None or time.monotonic()-detached_at>60:
            raise RuntimeError('Bounded idle reconnect identity expired')
        c=BluetoothRamSerial(ready_timeout=30);p=RamPhone(c);p.identify()
        save('same_owner_rebound_for_cleanup',status=h.rebind_for_cleanup(p,identity))
    try:
        p.identify();save('initial',state=p.state(),output=str(out))
        save('prepared',providers=h.prepare())
        if wants_voice:
            wait_for_prepared_start(h,None,save)
            voice=VoiceProcess(out);voice.wait('network_ready',45)
            h.ready_for_start()
        elif local_audio:
            voice=LocalAudioLease(out)
            save('local_audio_prepared',network_used=False,recording=False,microphone_forwarded=False)
        h.start();end=time.monotonic()+10
        while True:
            observation=h.termination();s=observation.get('status',{})
            if s.get('service_phase')==3 and s.get('hf_phase')==0 and s.get('sco_phase')==0:break
            if observation['native_cleanup_verified'] or time.monotonic()>end:
                raise RuntimeError('Native idle published HF service not observed')
            time.sleep(.25)
        save('service_published',observation=observation)
        if fresh:
            identity=h.idle_service_identity();detached_at=time.monotonic()
            save('intentional_idle_detach',state=identity[0],owner_pid=identity[1])
            c.close()
            subprocess.run(['open','-n','-W','-g','-a',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),
                '--stdout',str(out/'disconnect.jsonl'),'--stderr',str(out/'disconnect.stderr'),
                '--args','--workdir',str(ROOT),'native-disconnect'],check=True,timeout=15)
            rows=[json.loads(x) for x in (out/'disconnect.jsonl').read_text().splitlines() if x]
            if not any(r.get('event')=='native_phone_disconnected' and r.get('status')==0 and
                       r.get('connected') is False for r in rows):
                raise RuntimeError('Target ACL disconnect not confirmed')
            save('target_ACL_disconnected',other_devices_touched=False)
            # Own the new ACL via the live control transport before launching
            # the legacy SDP helper. Otherwise that helper owns the ACL and
            # closes it on its fixed 25-second diagnostic timeout, including
            # the system HFP connection while we await user readiness.
            recover_control()
        if fresh:
            # macOS discovers/opens native HFP on this new ACL itself (observed
            # before legacy helper launch). Do not create the obsolete AG
            # object: its timed disconnect may tear down the system profile.
            save('system_profile_only',legacy_gateway_launched=False)
        else:
            helper=subprocess.Popen(['open','-n','-W','-g','-a',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),
                '--stdout',str(out/'system-gateway.jsonl'),'--stderr',str(out/'system-gateway.stderr'),
                '--args','--workdir',str(ROOT),'native-gateway'])
        started=time.monotonic();end=started+50;last=None;last_inventory=0;endpoint_ready=False
        while time.monotonic()<end:
            if fresh and c.closed and time.monotonic()-started>=8:recover_control()
            if not c.closed:
                observation=h.termination()
                if observation!=last:save('phone',observation=observation);last=observation
                if observation['native_cleanup_verified']:break
            if time.monotonic()-last_inventory>=3:
                last_inventory=time.monotonic()
                result=subprocess.run([str(ROOT/'build/bluetooth/w300-coreaudio-probe')],cwd=ROOT,
                    capture_output=True,text=True,timeout=4)
                save('inventory',returncode=result.returncode,observations=[json.loads(x) for x in result.stdout.splitlines() if x])
                endpoint_ready=result.returncode==0
            if (wants_audio and not c.closed and endpoint_ready and
                    observation.get('status',{}).get('hf_phase')==5):break
            time.sleep(.25)
        if wants_audio:
            if c.closed or not endpoint_ready or h.status()['hf_phase']!=5:
                raise RuntimeError('Verified native HFP and CoreAudio endpoint required')
            if voice.finished():raise RuntimeError('Voice backend ended during HFP setup')
            save('microphone_starting',maximum_TALK_seconds=20)
            voice.command('start');report['audio_started']=True;voice.wait('audio_ready',8)
            observe_voice(h,voice,save)
    except Exception as exc:save('probe_error',detail=str(exc))
    finally:
        if voice is not None:voice.command('stop')
        if voice is not None and not h.start_attempted:
            voice.command('release');voice.reap()
            report['voice_events']=list(voice.history)
            save('voice_released_without_native_start')
        if identity is not None and c.closed and not reconnect_attempted:
            try:recover_control()
            except Exception as exc:save('control_recovery_held',detail=str(exc))
        if h.start_attempted and not h.cleanup_verified:
            if not h.failed and not h.stop_attempted and not c.closed:
                try:save('stop',result=h.stop())
                except Exception as exc:save('stop_unconfirmed',detail=str(exc))
            last_error=None;diagnostic_read=False
            while not h.cleanup_verified:
                try:
                    observation=h.termination()
                    if observation['native_cleanup_verified']:save('native_cleanup',observation=observation);break
                    if observation.get('status',{}).get('phase')==12 and not diagnostic_read:
                        diagnostic_read=True
                        save('dsp_cached_diagnostics',atomic=False,status=h.dsp_diagnostics())
                        save('path_at_stop',atomic=False,status=h.path_diagnostics())
                        save('first_stop_trigger',status=h.stop_diagnostics())
                except Exception as exc:
                    if str(exc)!=last_error:save('cleanup_held',detail=str(exc));last_error=str(exc)
                time.sleep(1)
        if h.cleanup_verified:
            terminal=h.termination()
            if not terminal['native_cleanup_verified']:
                raise RuntimeError('Terminal cleanup evidence changed')
            report['native_cleanup_verified']=True
            save('terminal_cleanup',observation=terminal)
            if voice is not None:
                voice.command('release');voice.reap()
                report['voice_events']=list(voice.history);save('voice_released_after_native_cleanup')
            if terminal['screen_open']:h.release()
            save('released',state=p.state())
        if helper is not None:
            # No kill: preserve pending system callbacks. The old diagnostic
            # exits itself after its bounded discovery/connection interval.
            try:helper.wait(timeout=60)
            except subprocess.TimeoutExpired:save('system_helper_still_running')
        c.close();save('finished')
if __name__=='__main__':main()
