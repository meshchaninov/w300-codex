"""Transport-independent provisioning of the verified conversation RAM bundle.

prepare() installs code and commits the screen, but does not start Bluetooth,
audio or workers. start() is separate. No operation is automatically retried.
The caller owns call supervision and must not replace a running screen.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import struct

from ram_loader_host import ROOT, validate_package, ResidentError
from bluetooth_ram_transport import AtCommandRejected

PROVIDERS = ('hf', 'dsp', 'route', 'owner')
STATUS_FIELDS = ('screen_error', 'stopping', 'phase', 'error', 'pid',
                 'hf_busy', 'dsp_phase', 'route_phase', 'audio_phase', 'sco_phase',
                 'hf_phase', 'service_phase')
DSP_FIELDS = ('phase', 'error', 'pending', 'seen', 'callback_result', 'lease_phase',
              'active', 'busy', 'monitor_dirty', 'monitor_writes', 'pause_used',
              'port_uncertain', 'port_sends', 'port_replies', 'port_status',
              'port_opcode', 'port_reply_opcode', *(f'sample_{i}' for i in range(8)),
              *(f'monitor_io_{i}' for i in range(3)), 'callback_pid', 'bluetooth_pid',
              'stop_requested', 'idle_ticks')
PATH_FIELDS = ('phase','error','stop_requested','wait_phase','ui_ticks','keepalive',
               'hf_cancel','bridge_close_requested','bridge_sco_stop','record_error',
               'service_error','incoming_error','guard_error','audio_error',
               'route_error','route_native_status','route_phase','route_held',
               'audio_active','accessory','bluetooth_flag','slot_3','slot_4',
               'slot_5','slot_6','slot_7','slot_9','slot_16','codec_196',
               'dsp_dispatch_active','dsp_phase','dsp_error')
STOP_FIELDS = ('reason','phase','ui_ticks','dsp_phase','dsp_error','audio_active',
               'hf_phase','sco_phase')
SHARED_FIELDS = ('entries','total_ticks','current_ticks','maximum_ticks',
                 'recovered','refusal','last_count','last_mode')
ROUTE_DETAIL_FIELDS = (
    *(f'identity_saved_{i}' for i in range(4)),
    *(f'backup_{i}' for i in range(5)), *(f'expected_{i}' for i in range(5)),
    *(f'identity_current_{i}' for i in range(4)), *(f'current_{i}' for i in range(5)),
    'callback_0','callback_1','active_paths','profile_index','audio_27','audio_29',
    'accessory','bluetooth_flag')


class ScreenStateChanged(RuntimeError):
    pass


@dataclass(frozen=True)
class Package:
    name: str
    blob: bytes
    tag: int
    kind: int = 0
    image_bytes: int = 0


@dataclass(frozen=True)
class Bundle:
    providers: tuple
    screen: Package
    route_diagnostics_available: bool = False

    @classmethod
    def load(cls, root=ROOT):
        root = Path(root)
        directory = root / 'build/conversation-providers'
        screen_dir = root / 'build/conversation-screen'
        manifest = json.loads((directory / 'manifest.json').read_text())
        proof = json.loads((directory / 'verification.json').read_text())
        screen_plan = json.loads((screen_dir / 'plan.json').read_text())
        screen_proof = json.loads((screen_dir / 'verification.json').read_text())
        if proof.get('passed') is not True or screen_proof.get('passed') is not True:
            raise ValueError('RAM bundle has no passing offline verification')
        packages = []
        hashes = {}
        for name in PROVIDERS:
            entry = manifest['providers'][name]
            blob = (directory / name / 'provisioner.ram').read_bytes()
            meta = validate_package(blob)
            if (meta['sha256'] != entry['provisioner_sha256'] or
                    meta['sha256'] != proof['provisioners'][name] or
                    meta['tag'] != entry['provisioner_tag']):
                raise ValueError('Unverified provisioner: ' + name)
            packages.append(Package(name, blob, meta['tag'], entry['kind'], entry['image_bytes']))
            hashes[name] = entry['package_sha256']
        blob = (screen_dir / 'screen.ram').read_bytes()
        meta = validate_package(blob)
        if (meta['sha256'] != screen_plan['sha256'] or meta['sha256'] != screen_proof['screen_sha256'] or
                meta['tag'] != screen_plan['tag'] or hashes != screen_plan['provider_packages'] or
                hashes != screen_proof['provider_packages']):
            raise ValueError('Screen does not match verified provider bundle')
        return cls(tuple(packages), Package('screen', blob, meta['tag']),
                   screen_plan.get('route_diagnostics') is True)


class ConversationHost:
    def __init__(self, phone, bundle):
        self.phone = phone
        self.bundle = bundle
        self.sid = None
        self.prepared = False
        self.start_attempted = False
        self.stop_attempted = False
        self.closed_status_rejection = False
        self.cleanup_verified = False
        self.failed = False
        self.progress = []
        self.current_generation_seen = False
        self.restart_pending_observed = False

    def idle_service_identity(self):
        """Capture our active but audio-idle service before a planned reconnect.

        This does not authorize adopting another call or retrying mutations.
        The caller retains this host and performs one bounded reconnect.
        """
        if self.failed or self.stop_attempted or self.cleanup_verified:
            raise RuntimeError('Cannot detach an uncertain or ended service')
        status=self.status()
        expected=dict(phase=2,screen_error=0,error=0,stopping=0,hf_phase=0,
                      sco_phase=0,audio_phase=0,route_phase=0,dsp_phase=1,service_phase=3)
        if any(status.get(k)!=v for k,v in expected.items()) or not status['pid']:
            raise RuntimeError('Service is not published and audio-idle')
        return self._state(mode=2,tag=self.bundle.screen.tag),status['pid']

    def rebind_for_cleanup(self,phone,identity):
        """Read and match our session after an intentional idle-link disconnect.

        Rebind only this already-started host. No START/upload/restart, no
        adoption by a fresh host, and no clearing of prior failure/STOP flags.
        """
        if (not self.prepared or not self.start_attempted or self.failed or
                self.stop_attempted or self.cleanup_verified or
                not getattr(self.phone.serial,'closed',False) or
                not getattr(phone.serial,'ram_protocol_verified',False)):
            raise RuntimeError('Cleanup rebind preconditions failed')
        expected,pid=identity
        if phone.state()!=expected:
            raise RuntimeError('Resident identity changed during disconnect')
        previous=self.phone;self.phone=phone
        try:
            status=self.status()
            if status['pid']!=pid or status['screen_error']:
                raise RuntimeError('Native owner changed during disconnect')
        except BaseException:
            self.phone=previous;raise
        return status

    def resume(self, previous, *, explicit_restart=False):
        """Reuse our retained package within the same live control connection.

        There is no adoption across reconnects or unconfirmed calls. An
        explicit caller request can restart the same still-open screen after
        verified cleanup; normal supervision waits for a new user session. Provider
        code/exports are independently revalidated by the native screen.
        """
        if self.sid is not None or self.failed:
            raise RuntimeError('Preparation already attempted')
        if (previous.phone is not self.phone or not previous.cleanup_verified or
                previous.bundle.screen.blob != self.bundle.screen.blob):
            return False
        state = self.phone.state()
        length = len(self.bundle.screen.blob)
        if (not state or not state['open'] or state['mode'] != 1 or state['error'] or
                (state['sid'] <= previous.sid and not
                 (explicit_restart and state['sid'] == previous.sid)) or state['tag'] != self.bundle.screen.tag or
                state.get('received') != length or state.get('total') != length):
            return False
        self.sid = state['sid']; self.prepared = True
        return True

    def _state(self, *, mode=None, tag=None):
        state = self.phone.state()
        if (not state or not state['open'] or state['sid'] != self.sid or state['error'] or
                (mode is not None and state['mode'] != mode) or
                (tag is not None and state['tag'] != tag)):
            raise ScreenStateChanged('Resident screen changed or is not ready; no automatic retry')
        return state

    def _message(self, package, words, command=0):
        self._state(mode=2, tag=package.tag)
        count = self.phone.request(8, self.sid, 1, command << 8, *([0] * 31))
        reply = self.phone.command(9, self.sid, self.phone.last_sequence)
        if count != words * 4 or not re.fullmatch(r'\+ERAM:D,[0-9a-fA-F]{' + str(words * 8) + '}', reply):
            raise ValueError('Invalid module status response')
        return struct.unpack('<' + 'I' * words, bytes.fromhex(reply.split(',')[1]))

    def prepare(self):
        if self.failed or self.sid is not None:
            raise RuntimeError('This preparation was already attempted')
        try:
            state = self.phone.state()
            # Never stop/replace an active or cleanup-pending foreign module.
            if not state or not state['open'] or state['mode'] not in (0, 1) or state['error']:
                raise RuntimeError('Open an idle resident RAM screen before preparation')
            self.sid = state['sid']
            if getattr(self.phone, 'version', 0) == 4:
                identity = hashlib.sha256(b''.join(p.blob for p in (*self.bundle.providers, self.bundle.screen))).hexdigest()
                if getattr(self.phone, 'local_bundle_id', None) != identity:
                    raise ValueError('Installed local app differs from the verified Mac bundle; no upload attempted')
                if state['mode'] != 1 or state['tag'] != self.bundle.screen.tag:
                    raise RuntimeError('Local app is not ready; no upload attempted')
                self.prepared = True
                self.progress.append(dict(local_app=True, upload_bytes=0))
                return list(self.progress)
            for package in self.bundle.providers:
                self._state(mode=state['mode'], tag=state['tag'])
                self.phone.upload(self.sid, package.blob)
                self._state(mode=1, tag=package.tag)
                if self.phone.request(5, self.sid) != package.tag:
                    raise ValueError('Provisioner start tag mismatch')
                attempted, status, code, kind, size = self._message(package, 5)
                if (attempted != 1 or status not in (1, 2) or kind != package.kind or
                        size != package.image_bytes or code & 31 or
                        not 0x4c000000 <= code <= 0x4e000000 - size):
                    raise RuntimeError('Provider was not verified in phone RAM: ' + package.name)
                self.progress.append(dict(provider=package.name, reused=status == 2, code=code))
                self.phone.stop(self.sid)
                state = self._state(mode=1, tag=package.tag)
            self._state(mode=state['mode'], tag=state['tag'])
            self.phone.upload(self.sid, self.bundle.screen.blob)
            self._state(mode=1, tag=self.bundle.screen.tag)
            self.prepared = True
            return list(self.progress)
        except BaseException:
            self.failed = True
            raise

    def start(self):
        if self.failed or not self.prepared or self.start_attempted:
            raise RuntimeError('A fresh verified preparation is required; start is never retried')
        self.start_attempted = True
        try:
            self._state(mode=1, tag=self.bundle.screen.tag)
            if self.phone.request(5, self.sid) != self.bundle.screen.tag:
                raise ValueError('Conversation screen start tag mismatch')
        except BaseException:
            self.failed = True
            raise

    def ready_for_start(self):
        if self.failed or not self.prepared or self.start_attempted:
            raise RuntimeError('No idle prepared conversation')
        return self._state(mode=1,tag=self.bundle.screen.tag)

    def status(self):
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('Conversation is not available for status')
        result = dict(zip(STATUS_FIELDS, self._message(self.bundle.screen, len(STATUS_FIELDS))))
        if result['phase'] != 11:
            self.current_generation_seen = True
            self.restart_pending_observed = False
        return result

    def dsp_diagnostics(self):
        """Read cached non-atomic RAM fields; never access the DSP or MMIO."""
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for DSP diagnostics')
        return dict(zip(DSP_FIELDS, self._message(self.bundle.screen, len(DSP_FIELDS), 3)))

    def path_diagnostics(self):
        """Native RAM flags only; no MMIO or provider calls."""
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for path diagnostics')
        return dict(zip(PATH_FIELDS, self._message(self.bundle.screen, len(PATH_FIELDS), 4)))

    def route_diagnostics(self):
        """Bounded cached worker state plus read-only native RAM, v8 screen."""
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for route diagnostics')
        if not self.bundle.route_diagnostics_available:
            return None
        cached=self._message(self.bundle.screen,28,10)
        details=dict(zip(ROUTE_DETAIL_FIELDS,self._message(self.bundle.screen,len(ROUTE_DETAIL_FIELDS),11)))
        return dict(cached=list(cached),cached_available=cached[0]!=0xffffffff,details=details,atomic=False)

    def stop_diagnostics(self):
        """First native stop trigger, retained after the live flags change."""
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for stop diagnostics')
        return dict(zip(STOP_FIELDS, self._message(self.bundle.screen, len(STOP_FIELDS), 5)))

    def stop_paths(self):
        """Frozen stock AUC table; tag/PID inferred from original open handler."""
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for path records')
        words = self._message(self.bundle.screen, 25, 6) + self._message(self.bundle.screen, 25, 7)
        raw = struct.pack('<50I', *words)
        return [dict(index=i, raw=raw[i*20:(i+1)*20].hex(),
                     handle=raw[i*20+1:i*20+7].hex(),
                     frequency=raw[i*20+2], priority=raw[i*20+8],
                     tag=struct.unpack_from('<I', raw, i*20+12)[0],
                     client_pid=struct.unpack_from('<I', raw, i*20+16)[0])
                for i in range(10) if raw[i*20]]

    def stock_audio_process(self):
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for process identity')
        words=self._message(self.bundle.screen,16,8)
        raw=struct.pack('<16I',*words)
        return dict(pid=words[0],valid=bool(words[1]),pcb=words[2],name_pointer=words[3],
                    name=raw[16:].split(b'\0',1)[0].decode('ascii'))

    def shared_diagnostics(self):
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No owned conversation for shared audio diagnostics')
        return dict(zip(SHARED_FIELDS,self._message(self.bundle.screen,len(SHARED_FIELDS),9)))

    def _closed_after_rejection(self, exc):
        if not isinstance(exc, (ResidentError, AtCommandRejected, ScreenStateChanged)):
            return None
        if isinstance(exc, ResidentError) and (exc.code != 1 or exc.operation != 8):
            return None
        closed = self.phone.state()
        if (not closed or closed['sid'] != self.sid or closed['tag'] != self.bundle.screen.tag or
                closed['open'] or closed['mode'] not in (1, 3) or closed['error'] not in (0, 1)):
            return None
        self.closed_status_rejection = closed['error'] == 1
        self.cleanup_verified = closed['mode'] == 1 and not self.restart_pending_observed
        return {'screen_open': False, 'native_cleanup_verified': self.cleanup_verified}

    def termination(self):
        """Read completion even after Back, without issuing a new command.

        This bundle returns RAM_STOP/RAM_TICK zero only after CONV_DONE.
        The resident holds mode=STOPPING while open=0, then closes the Book
        and publishes READY. A changed session or package is not evidence.
        """
        if not self.prepared or not self.start_attempted:
            raise RuntimeError('No verified running screen to observe')
        state = self.phone.state()
        allowed_error = (0, 1) if self.closed_status_rejection else (0,)
        if (not state or state['sid'] != self.sid or state['tag'] != self.bundle.screen.tag or state['error'] not in allowed_error):
            raise RuntimeError('Conversation identity changed; cleanup unconfirmed')
        if not state['open'] and state['mode'] in (1, 3):
            self.cleanup_verified = state['mode'] == 1 and not self.restart_pending_observed
            return {'screen_open': False, 'native_cleanup_verified': self.cleanup_verified}
        if state['open'] and state['mode'] == 2:
            try:
                status = self.status()
            except (ResidentError, AtCommandRejected, ScreenStateChanged) as exc:
                # Back can reject the already queued pure status command or
                # its result read. Accept only an independently observed close
                # of this exact screen. No mutation or status request is resent.
                closed = self._closed_after_rejection(exc)
                if closed is None: raise
                return closed
            # CONV_RESTART clears the stop snapshot synchronously but the OSE
            # worker leaves old DONE asynchronously. DONE + no fresh STOP is
            # pending startup, never proof that this generation has finished.
            if status['phase'] == 11 and not self.current_generation_seen:
                if self.stop_diagnostics()['reason']:
                    self.current_generation_seen = True
                    self.restart_pending_observed = False
                else:
                    self.restart_pending_observed = True
            self.cleanup_verified = status['phase'] == 11 and self.current_generation_seen
            return {'screen_open': True, 'native_cleanup_verified': self.cleanup_verified,
                    'restart_pending': self.restart_pending_observed, 'status': status}
        raise RuntimeError('Unexpected resident state; cleanup unconfirmed')

    def stop(self):
        if self.failed or not self.start_attempted or self.stop_attempted:
            raise RuntimeError('No owned conversation to stop')
        self.stop_attempted = True
        # Keep the GUI running while its independent providers finish. A stop
        # ACK alone must never be treated as native/DSP restoration evidence.
        try:
            values = self._message(self.bundle.screen, len(STATUS_FIELDS), 1)
            if values[1] != 1:
                raise RuntimeError('Screen did not acknowledge stop intent')
        except BaseException as exc:
            closed = self._closed_after_rejection(exc)
            if closed is not None:
                return {'stop_posted': False, 'stop_raced_with_Back': True,
                        'native_cleanup_verified': closed['native_cleanup_verified']}
            self.failed = True
            raise
        return {'stop_posted': True, 'native_cleanup_verified': False}

    def release(self):
        observation = self.termination()
        if not observation['native_cleanup_verified'] or observation.get('status', {}).get('hf_busy', 0):
            raise RuntimeError('Native cleanup is not complete; retain screen and audio endpoint')
        if observation['screen_open']:
            try:
                self.phone.stop(self.sid)
            except (AtCommandRejected, ScreenStateChanged) as exc:
                closed = self._closed_after_rejection(exc)
                if closed is None or not closed['native_cleanup_verified']:
                    raise
        self.cleanup_verified = True
        self.prepared = False
        self.start_attempted = False
        return {'native_cleanup_verified': True, 'screen_module_stopped': True}


if __name__ == '__main__':
    bundle = Bundle.load()
    print(json.dumps({'bundle_valid': True, 'hardware_access': False,
                      'screen_tag': bundle.screen.tag,
                      'packages': [{'name': p.name, 'bytes': len(p.blob),
                                    'sha256': hashlib.sha256(p.blob).hexdigest()}
                                   for p in (*bundle.providers, bundle.screen)]}, indent=2))
