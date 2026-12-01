"""Private FIFO stdio for a signed macOS app launched by LaunchServices.

Launching the bundle executable directly inherits the caller's TCC attribution.
Use open's documented stdin/stdout paths without changing the authorized app.
"""
import ctypes
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time
import uuid


class LaunchServicesProcess:
    # The already authorized Swift helper uses Foundation read(upToCount:).
    # On this macOS it waits for a full block while stdin remains open.
    # JSON whitespace padding avoids changing the signed app for this fix.
    stdin_block_size = 4096

    def __init__(self, app, arguments, *, launcher=None):
        self.app = Path(app).resolve()
        self.binary = self.app / 'Contents/MacOS/w300-control'
        self.token = uuid.uuid4().hex
        self.directory = tempfile.TemporaryDirectory(prefix='w300-control-')
        root = Path(self.directory.name)
        self.input_path, self.output_path = root / 'input', root / 'output'
        for path in (self.input_path, self.output_path): os.mkfifo(path, 0o600)
        # Hold both ends only until READY proves that the app owns its ends.
        # Afterwards real app exit produces EOF, and parent exit closes stdin.
        self.input_hold = os.open(self.input_path, os.O_RDWR | os.O_NONBLOCK)
        output_read = os.open(self.output_path, os.O_RDONLY | os.O_NONBLOCK)
        self.output_hold = os.open(self.output_path, os.O_WRONLY | os.O_NONBLOCK)
        self.stdin = os.fdopen(os.open(self.input_path, os.O_WRONLY | os.O_NONBLOCK), 'wb', buffering=0)
        self.stdout = os.fdopen(output_read, 'rb', buffering=0)
        self.attached = False; self.eof = False; self.cleaned = False
        command = launcher or ['open', '-n', '-W', '-g', '-a', str(self.app)]
        self.launcher = subprocess.Popen([
            *command, '--stdin', str(self.input_path), '--stdout', str(self.output_path),
            '--stderr', str(root / 'stderr.log'), '--args', *arguments,
            '--control-session', self.token], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def connected(self):
        self.attached = True
        self.prepare_close()

    def prepare_close(self):
        for name in ('input_hold', 'output_hold'):
            value = getattr(self, name)
            if value is not None:
                os.close(value); setattr(self, name, None)

    def poll(self):
        if self.eof: return 0
        if not self.attached and self.launcher.poll() not in (None, 0): return self.launcher.returncode
        return None

    @property
    def returncode(self):
        return self.poll()

    def wait(self, timeout=None):
        deadline = time.monotonic() + (timeout if timeout is not None else 60)
        with selectors.SelectSelector() as selector:
            selector.register(self.stdout, selectors.EVENT_READ)
            while not self.eof:
                # On macOS a FIFO's EOF readiness may already have been
                # consumed by the protocol reader. Probe the nonblocking fd
                # before waiting for another readiness notification.
                try:
                    chunk = os.read(self.stdout.fileno(), 4096)
                except BlockingIOError:
                    chunk = None
                if chunk == b'':
                    self.eof = True
                    break
                if chunk is not None:
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise subprocess.TimeoutExpired('W300 Control FIFO EOF', timeout)
        # FIFO EOF proves the app closed its only output writer. open -W can
        # return early for fast apps, so its exit alone is never this proof.
        try: self.launcher.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            self.launcher.terminate(); self.launcher.wait(timeout=2)
        if not self.cleaned:
            self.cleaned = True; self.directory.cleanup()
        return 0

    def _signal(self, number):
        # Only a process with this random launch token AND exact bundle binary
        # can be signalled. Never kill by application name or bundle ID.
        result = subprocess.run(['pgrep', '-f', 'control-session ' + self.token],
                                capture_output=True, text=True, check=False)
        lib = ctypes.CDLL('/usr/lib/libproc.dylib')
        lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        lib.proc_pidpath.restype = ctypes.c_int
        for raw in result.stdout.splitlines():
            pid = int(raw)
            if pid == self.launcher.pid: continue
            buf = ctypes.create_string_buffer(4096)
            if lib.proc_pidpath(pid, buf, len(buf)) > 0 and Path(os.fsdecode(buf.value)).resolve() == self.binary:
                try: os.kill(pid, number)
                except ProcessLookupError: pass

    def terminate(self): self._signal(signal.SIGTERM)
    def kill(self): self._signal(signal.SIGKILL)
