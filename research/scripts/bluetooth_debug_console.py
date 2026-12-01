"""Development console retaining one Bluetooth control owner across safe RAM trials.

Commands: prepare, probe, call, state, close. Voice starts only on explicit call.
No flash, OBEX, default audio changes or automatic mutation retry.
"""
import json,sys,time,subprocess
from datetime import datetime,timezone
from bluetooth_ram_transport import BluetoothRamSerial
from ram_loader_host import ROOT,RamPhone
from conversation_ram_host import Bundle,ConversationHost
from bluetooth_conversation import CallRunner,CleanupHeld,VoiceProcess

DTE_FIELDS=('opens','closes','rx_bytes','tx_bytes','errors','flow_events','last_flow',
            'connection','credits','queued_HFP_bytes','HFP_error','last_rx_size',
            'context_id','claimed','incoming_phase','peer_connection')
class Silent:
    def wait(self,event,timeout):
        if event!='network_ready':raise RuntimeError('Audio disabled in diagnostic probe')
    def command(self,command):
        if command=='start':raise RuntimeError('Audio disabled in diagnostic probe')
    def poll(self):return set()
    def finished(self):return False
    def reap(self):pass

def emit(event,**fields):print(json.dumps(dict(event=event,**fields)),flush=True)

class ProfileWindow:
    """Keep SLC observable before cleanup; inventory is read-only, no audio IO."""
    def __init__(self,notify,clock=time.monotonic,inventory=None):
        self.clock=clock;self.notify=notify;self.deadline=clock()+40
        self.ready_at=None;self.last_inventory=None
        self.inventory=inventory or self.read_inventory
    @staticmethod
    def read_inventory():
        p=subprocess.run([str(ROOT/'build/bluetooth/w300-coreaudio-probe')],
            cwd=ROOT,capture_output=True,text=True,timeout=4)
        if p.returncode not in (0,3):raise RuntimeError('CoreAudio inventory failed')
        return dict(available=p.returncode==0,observations=[json.loads(x) for x in p.stdout.splitlines() if x])
    def observe(self,event,fields):
        if event=='phone_status' and fields.get('hf_phase')==5 and self.ready_at is None:
            self.ready_at=self.clock()
    def stop_requested(self):
        now=self.clock()
        if now>=self.deadline:return True
        if self.ready_at is None:return False
        if self.last_inventory is None or now-self.last_inventory>=3:
            self.last_inventory=now
            self.notify('CoreAudio_inventory',**self.inventory())
        return now-self.ready_at>=10

class DiagnosticHost(ConversationHost):
    def __init__(self,*args):super().__init__(*args);self.diag_at=0
    def termination(self):
        observation=super().termination()
        status=observation.get('status',{})
        if observation['screen_open'] and status.get('phase')==2 and time.monotonic()-self.diag_at>=5:
            self.diag_at=time.monotonic()
            values=self._message(self.bundle.screen,16,2)
            emit('phone_DTE',**dict(zip(DTE_FIELDS,values)))
        return observation

def main():
    control=BluetoothRamSerial();phone=RamPhone(control);host=None;last=None
    root=ROOT/'build/voice/bluetooth-calls'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root.mkdir();count=0
    try:
        phone.identify();emit('console_ready',state=phone.state(),output=str(root),microphone_started=False)
        for line in sys.stdin:
            command=line.strip()
            if command=='state':emit('state',state=phone.state());continue
            if command=='prepare':
                if host and host.start_attempted and not host.cleanup_verified:
                    raise RuntimeError('Cannot replace unconfirmed session')
                bundle=Bundle.load();host=DiagnosticHost(phone,bundle)
                if last and host.resume(last,explicit_restart=True):emit('prepared',reused_verified_screen=True)
                else:emit('prepared',providers=host.prepare())
                continue
            if command=='close':
                if host and host.start_attempted and not host.cleanup_verified:
                    raise RuntimeError('Cannot close before native cleanup proof')
                emit('closing');break
            if command not in ('probe','call'):raise ValueError('Unsupported console command')
            if not host or not host.prepared:raise RuntimeError('Prepare an idle screen first')
            count+=1;output=root/(str(count)+'-'+command);output.mkdir()
            events=[];profile_ready=False
            def notify(event,**fields):
                nonlocal profile_ready
                if event=='phone_status' and fields.get('hf_phase')==5:profile_ready=True
                if command=='probe':window.observe(event,fields)
                row=dict(event=event,**fields);events.append(row)
                (output/'events.json').write_text(json.dumps(events,indent=2));emit(event,**fields)
            window=ProfileWindow(notify)
            voice=Silent() if command=='probe' else VoiceProcess(output)
            options=dict(endpoint=lambda:False,stop_requested=window.stop_requested) if command=='probe' else dict(maximum_seconds=20)
            runner=CallRunner(host,control,voice,notify=notify,**options)
            try:
                try:runner.run()
                except CleanupHeld as exc:
                    emit('cleanup_held',detail=str(exc));runner.await_cleanup()
            finally:(output/'supervisor-report.json').write_text(json.dumps(runner.report,indent=2))
            last=host
            emit('trial_finished',profile_ready=profile_ready,report=str(output/'supervisor-report.json'),state=phone.state(),microphone_started=runner.audio_started)
    finally:control.close()
if __name__=='__main__':main()
