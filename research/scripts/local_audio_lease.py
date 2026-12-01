"""Silent CoreAudio lease for native cleanup tests; no network or recording."""
import json,subprocess,time
from ram_loader_host import ROOT

class LocalAudioLease:
    def __init__(self,output,command=None):
        self.command_line=command or [str(ROOT/'build/bluetooth/w300-audio-stream'),
            '--until-stopped','--input-gain','1','--output-gain','0']
        self.path=output/'local-audio.jsonl'
        self.writer=self.path.open('w');self.reader=self.path.open()
        self.process=None;self.history=[];self.seen=set();self.sent=set()
    def command(self,action):
        if action not in ('start','stop','release'):raise ValueError('Unknown audio action')
        if action in self.sent:return
        self.sent.add(action)
        if action=='start':
            self.process=subprocess.Popen(self.command_line,cwd=ROOT,stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,stderr=self.writer)
        elif action=='stop':
            # Input is already discarded; output is silence. Keep the endpoint
            # alive until the parent verifies native DSP/route restoration.
            self.history.append(dict(event='local_audio_held',microphone_forwarded=False))
        elif self.process is not None:
            self.process.stdin.close()
    def poll(self):
        for line in self.reader:
            try:row=json.loads(line)
            except ValueError:continue
            self.history.append(row);self.seen.add(row.get('event'))
            if row.get('event')=='stream_started':
                if row.get('input')!=0 or row.get('output')!=0:raise RuntimeError('Local audio start failed')
                self.seen.add('audio_ready')
        return set(self.seen)
    def finished(self):
        self.poll()
        return self.process is not None and self.process.poll() is not None
    def wait(self,event,timeout,cancelled=lambda:False):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if cancelled():raise InterruptedError("Local preparation cancelled")
            if event in self.poll():return
            if self.finished():raise RuntimeError('Local audio ended before '+event)
            time.sleep(.05)
        raise TimeoutError('Local audio did not report '+event)
    def reap(self):
        self.command('release')
        if self.process is not None:self.process.wait(timeout=15)
        self.poll();self.reader.close();self.writer.close()
