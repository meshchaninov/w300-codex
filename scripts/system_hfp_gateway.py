"""Use macOS profile discovery on a fresh W300 ACL; retain DUN for next call.

No raw HFP AG, legacy gateway object, USB or audio IO. Reconnect only the
published audio-idle service we own, once, with same-session/PID proof.
"""
import json,subprocess,time
from bluetooth_ram_transport import BluetoothRamSerial
from ram_loader_host import ROOT,RamPhone

class SystemHfpGateway:
    def __init__(self,host,control,output,*,endpoint,serial_factory=BluetoothRamSerial,
                 phone_factory=RamPhone,disconnect=None,clock=time.monotonic):
        self.host,self.control,self.phone=host,control,host.phone
        self.output,self.endpoint=output,endpoint
        self.serial_factory,self.phone_factory=serial_factory,phone_factory
        self.disconnect=disconnect or self._disconnect
        self.clock=clock;self.started=False;self.closing=False
        self.identity=None;self.detached_at=None;self.reconnect_attempted=False
    def _disconnect(self):
        path=self.output/'system-disconnect.jsonl'
        subprocess.run(['open','-n','-W','-g','-a',str(ROOT/'build/bluetooth/W300 Bluetooth.app'),
            '--stdout',str(path),'--stderr',str(self.output/'system-disconnect.stderr'),
            '--args','--workdir',str(ROOT),'native-disconnect'],check=True,timeout=15)
        rows=[json.loads(line) for line in path.read_text().splitlines() if line]
        if not any(r.get('event')=='native_phone_disconnected' and r.get('status')==0 and
                   r.get('connected') is False for r in rows):
            raise RuntimeError('Target ACL disconnect not confirmed')
    def reconnect_for_cleanup(self):
        if self.reconnect_attempted or self.identity is None or self.clock()-self.detached_at>60:
            raise RuntimeError('No bounded owned reconnect available')
        self.reconnect_attempted=True
        candidate=self.serial_factory(ready_timeout=30)
        self.control=candidate
        phone=self.phone_factory(candidate)
        phone.identify()
        self.host.rebind_for_cleanup(phone,self.identity)
        self.phone=phone
    def gateway(self,action):
        if action=='start':
            if self.started:raise RuntimeError('System gateway start is never repeated')
            self.started=True
            self.identity=self.host.idle_service_identity()
            self.detached_at=self.clock()
            self.control.close()
            try:self.disconnect()
            finally:self.reconnect_for_cleanup()
        elif action=='close':
            if not self.host.cleanup_verified:
                raise RuntimeError('Native cleanup must precede system profile close')
            self.closing=True
        elif action!='status':raise ValueError('Unknown system gateway action')
        phase='idle' if not self.started else 'connecting'
        if self.closing:phase='closing' if self.endpoint() else 'closed'
        return dict(phase=phase,accepted=self.started,native_service_verified=self.identity is not None,
                    audio_proven=False,implementation='macOS system profile',
                    control_rebound=self.phone is self.host.phone)
