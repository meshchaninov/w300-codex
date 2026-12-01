"""One p19 Bluetooth voice call, max 15s, supervised via USB.

Start only when the user is ready to speak and a verified tag217 launcher is
listening. WebRTC connects before the phone audio lease. Cleanup always uses
the native ordered coordinator; never force-close AUC or replace a dirty module.
"""
import argparse
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from bt_hf_capsule_host import RamSerial, RamPhone, snapshot as hf_snapshot, ROOT
from auc_dispatch_capsule_host import snapshot as dsp_snapshot
from bt_hf_mic_cancel_snapshot import fixed, PROGRESS
from bt_hf_route_fields_snapshot import apply as apply_route, restore as verify_route
from bt_hf_route_fields_snapshot import snapshot as route_snapshot
from bt_hf_route_fields_snapshot import refused_without_mutation
from bt_capsule_host import VOICE_SHA
from build_ram_loader import sha

TAG = 217
GUARDS=('route_ready','route_control','codec_bytes','current_pid','controller_pid','generation','worker_busy_active','ROM_guards')


def wait_audio_paths(read, expected, sleep=time.sleep):
    """Three read-only observations; never reopen or resend an audio request."""
    stable=0;observations=[]
    for _ in range(20):
        value=read();observations.append(value)
        stable=stable+1 if value['codec_bytes']&255==expected else 0
        if stable==3:return observations
        sleep(.1)
    raise RuntimeError(f'Native audio path count did not settle at {expected}')


def restored(s):
    v = s['samples']
    return (not any(s[k] for k in ('busy','active','error','hook_error','phase')) and
            s['outcome'] in (1,3) and s['sampled']==1 and s['auc_calls']==1 and
            s['callback_pid']==s['auc_pid'] and s['callback_pointer']==0x448fc949 and
            v[:5]==[0,12,0x68b5b0d8,3,0x10001] and (v[5]&65535)==v[5]>>16 and
            1203<=v[6]<=8192 and v[7]==(12<<16)|149 and s['codec_capture_seen'] and
            s['slot_config7']==0x3000 and s['slot_config8']==0x1010)


def ordered_close(p, sid, report, sleep=time.sleep):
    # Read native cleanup progress first; do not repeat an already issued stop.
    diag = partial(fixed, p, sid, 64, ('phase','error','ticks'), expected_tag=TAG)
    state = diag()
    report['cleanup'] = [state]
    if state['phase']==0:
        report['stop_attempted'] = True
        report['stop_request'] = hf_snapshot(p,sid,2,expected_tag=TAG)
    for _ in range(200):
        state = diag(); report['cleanup'].append(state)
        if state['error'] or state['phase']==6:
            raise RuntimeError('Native cleanup pinned; retain launcher')
        if state['phase']==5: break
        sleep(.1)
    else: raise TimeoutError('Native cleanup pending; no forced close')
    dsp = dsp_snapshot(p,sid,19,expected_tag=TAG); report['final_DSP'] = dsp
    if report.get('DSP_start_attempted') and not restored(dsp):
        progress=fixed(p,sid,65,PROGRESS,expected_tag=TAG)
        report['final_progress']=progress
        # A refused command may never have entered the worker. Only exact
        # unchanged snapshot plus all-zero mutation/ownership counters proves
        # that case; a timeout, changed generation or partial write does not.
        if (dsp==report.get('DSP_before') and dsp['outcome']==2 and
                not any(dsp[k] for k in ('busy','active','calls','auc_calls')) and
                not any(progress.values())):
            report['DSP_start_refused_without_mutation']=True
        else:
            raise RuntimeError('DSP restoration not fully verified; retain launcher')
    route = route_snapshot(p,sid,expected_tag=TAG); report['final_route'] = route
    if any(route[k] for k in ('phase','error','native_status','busy','held','touched')) and not refused_without_mutation(route,report.get('route_before')):
        raise RuntimeError('Route still held; retain launcher')
    if 'route_before' in report: verify_route(p,sid,report,expected_tag=TAG)
    hf = hf_snapshot(p,sid,expected_tag=TAG); report['final_HF'] = hf
    if any(hf[k] for k in ('busy','claimed','data_handle','peer_connection','error','data_errors')):
        raise RuntimeError('HFP not closed; retain launcher')
    audio = list(hf_snapshot(p,sid,16,expected_tag=TAG).values())[21:29]
    report['final_AUC'] = audio
    if audio[0] or audio[1] or audio[4] or audio[5]:
        raise RuntimeError('Native AUC still held; retain launcher')
    report['ordered_stop_verified'] = True


class VoiceProcess:
    def __init__(self, output):
        self.events=queue.Queue(maxsize=128);self.history=[]
        self.log=(output/'client.log').open('w')
        self.process=subprocess.Popen([sys.executable,str(ROOT/'scripts/codex_live_audio.py'),
            '--control-stdin','--seconds','23','--output',str(output)],cwd=ROOT,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,bufsize=1)
        self.reader=threading.Thread(target=self.read,daemon=True);self.reader.start()
    def read(self):
        for line in self.process.stdout:
            try: row=json.loads(line)
            except ValueError: continue
            self.history.append(row)
            try:self.events.put_nowait(row)
            except queue.Full:return
    def wait(self,event,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            try:row=self.events.get(timeout=.1)
            except queue.Empty:
                if self.process.poll() is not None:raise RuntimeError('Voice client ended before '+event)
                continue
            if row.get('event')==event:return row
            if row.get('event')=='session_finished':raise RuntimeError('Voice client stopped before '+event)
        raise TimeoutError('Voice client did not report '+event)
    def command(self,value):
        self.process.stdin.write(value+'\n');self.process.stdin.flush()
    def close(self):
        if self.process.poll() is None:
            try:self.command('stop');self.process.stdin.close()
            except (BrokenPipeError,OSError):pass
            try:self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.reader.join(timeout=1);self.log.close()


class LocalSilence:
    """CoreAudio handshake only; microphone bytes discarded, no network."""
    def __init__(self,output):
        self.process=None;self.history=[];self.output=output
        self.events=queue.Queue()
    def wait(self,event,seconds):
        if event=='network_ready':return {'network':False}
        row=self.events.get(timeout=seconds)
        if row.get('event')!='stream_started' or row.get('input') or row.get('output'):
            raise RuntimeError('Local CoreAudio did not start')
        return row
    def read(self):
        for line in self.process.stderr:
            try:row=json.loads(line)
            except ValueError:continue
            self.history.append(row)
            if row.get('event')=='stream_started':self.events.put(row)
    def command(self,value):
        if value=='start':
            self.process=subprocess.Popen([str(ROOT/'build/bluetooth/w300-audio-stream'),'--seconds','15'],
                cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
            self.reader=threading.Thread(target=self.read,daemon=True);self.reader.start()
        elif value=='stop' and self.process:self.process.stdin.close()
    def close(self):
        if self.process:
            if self.process.poll() is None:
                self.command('stop')
                try:self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:self.process.terminate();self.process.wait(timeout=3)
            self.reader.join(timeout=1)


def main():
    global TAG
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',required=True)
    parser.add_argument('--guard-diagnostic',action='store_true',help='Use tag218 read-only preflight diagnostics')
    parser.add_argument('--guard-only',action='store_true',help='Local silence, no Codex network session or DSP operation')
    parser.add_argument('--countdown',action='store_true',help='Use tag222 fresh p20; display countdown before Bluetooth audio setup')
    args=parser.parse_args()
    if args.countdown:args.guard_diagnostic=True
    if args.guard_only and not args.guard_diagnostic:parser.error('--guard-only requires --guard-diagnostic')
    if args.guard_diagnostic:TAG=218
    if args.countdown:TAG=222
    output=ROOT/'build/voice'/('live-call-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir(parents=True,exist_ok=False)
    report=dict(status='starting',flash_writes=False,raw_audio_saved=False,guard_only=args.guard_only,
                physical_duplex_confirmed=False,maximum_active_seconds=15)
    voice=None;serial=None;p=None;sid=None;cleanup_error=None
    try:
        voice=(LocalSilence if args.guard_only else VoiceProcess)(output);voice.wait('network_ready',40)
        serial=RamSerial(args.port);p=RamPhone(serial);p.identify();state=p.state()
        report['initial']=state
        if not state or not state['open'] or state['mode']!=2 or state['tag']!=TAG:
            raise RuntimeError(f'Expected verified tag{TAG} listening screen')
        sid=state['sid']
        hf=partial(hf_snapshot,p,sid,expected_tag=TAG)
        dsp=partial(dsp_snapshot,p,sid,expected_tag=TAG)
        progress=partial(fixed,p,sid,65,PROGRESS,expected_tag=TAG)
        before=dsp(19);report['DSP_before']=before
        if before['busy'] or before['active'] or before['samples'][7]:
            raise RuntimeError('DSP owner already used or active; no repeat')
        if args.countdown and not args.guard_only:
            for command in (67,68,69):
                if p.request(8,sid,1,command<<8,*([0]*31))!=0:
                    raise RuntimeError('Unexpected countdown response')
                time.sleep(1)
        report['armed']=hf(8)
        subprocess.run(['open','-n',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),
                        '--args','--workdir',str(ROOT),'native-gateway'],check=True)
        for _ in range(40):
            current=hf()
            if current['hf_phase']==5:
                inventory=subprocess.run([str(ROOT/'build/bluetooth/w300-coreaudio-probe')],
                    cwd=ROOT,capture_output=True,text=True,timeout=3)
                if inventory.returncode==0:break
            time.sleep(.2)
        else:raise TimeoutError('Paired Bluetooth audio endpoint not available')
        voice.command('start');report['audio_ready']=voice.wait('audio_ready',7)
        for _ in range(30):
            current=hf()
            if current['sco_phase']==2:break
            if voice.process.poll() is not None:raise RuntimeError('Voice process exited before SCO')
            time.sleep(.1)
        else:raise TimeoutError('SCO not open')
        # Match the existing working probes: allow late native SCO events to
        # settle before opening the independent local AUC path.
        time.sleep(1)
        if args.countdown:
            read_guards=partial(fixed,p,sid,66,GUARDS,expected_tag=TAG)
            report['before_local_path_observations']=wait_audio_paths(read_guards,0)
        report['local_audio_attempted']=True;report['local_audio_request']=hf(14)
        for _ in range(30):
            audio=list(hf(16).values())[21:29]
            if audio[0]==2 and not audio[1]:break
            if audio[1]:raise RuntimeError('Local AUC open failed')
            time.sleep(.1)
        else:raise TimeoutError('Local AUC did not open')
        if args.countdown:
            report['after_local_path_observations']=wait_audio_paths(read_guards,1)
        apply_route(p,sid,report,expected_tag=TAG)
        if args.guard_diagnostic:
            report['start_guards']=fixed(p,sid,66,GUARDS,expected_tag=TAG)
        if args.guard_only:
            time.sleep(.5)
            report['settled_guards']=fixed(p,sid,66,GUARDS,expected_tag=TAG)
            report['status']='guard_diagnostic_no_DSP_operation'
            return
        if args.guard_diagnostic:
            guards=report['start_guards']
            if (guards['route_ready']!=1 or guards['current_pid']!=guards['controller_pid'] or
                    guards['worker_busy_active'] or guards['ROM_guards']!=7):
                raise RuntimeError('Live preflight guards refused start')
        if hf()['sco_phase']!=2:raise RuntimeError('SCO closed before DSP operation')
        report['DSP_start_attempted']=True
        try:report['DSP_start']=dsp(18)
        except Exception:
            if args.guard_diagnostic:
                report['refused_guards']=fixed(p,sid,66,GUARDS,expected_tag=TAG)
            raise
        report['progress']=[];active_seen=False;end=time.monotonic()+19
        while time.monotonic()<end:
            current=progress();report['progress'].append(current)
            if current['busy'] and current['stage']==6 and not active_seen:
                active_seen=True;print('Live Bluetooth voice window started (15 seconds).',flush=True)
            if not current['busy']:
                if not active_seen:raise RuntimeError('DSP bridge never reached active stage')
                break
            if voice.process.poll() is not None:break
            time.sleep(.2)
        else:raise TimeoutError('DSP audio lease did not finish on time')
        report['active_seen']=active_seen;report['status']='bounded_live_probe_finished'
    except BaseException as exc:
        report.update(status='failed',error=str(exc));raise
    finally:
        # Keep CoreAudio alive during native rollback. Closing SCO first can
        # race the native AUC callback that owns the DSP restoration sequence.
        if p is not None and sid is not None:
            try:
                ordered_close(p,sid,report)
                blob=(ROOT/'build/ram-loader/voice.ram').read_bytes()
                if sha(blob)!=VOICE_SHA:raise RuntimeError('Baseline voice module differs')
                p.upload(sid,blob);report['final_state']=p.state()
            except BaseException as exc:
                cleanup_error=exc;report['cleanup_error']=str(exc);report['status']='cleanup_unconfirmed'
        if serial:serial.close()
        if voice:
            voice.close();report['voice_events']=voice.history;report['voice_exit']=voice.process.returncode if voice.process else None
        (output/'phone-report.json').write_text(json.dumps(report,indent=2)+'\n')
        print('Report: '+str(output/'phone-report.json'),flush=True)
        if cleanup_error is not None:raise cleanup_error


if __name__=='__main__':main()
