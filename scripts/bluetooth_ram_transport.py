"""Resident RAM control over paired-phone RFCOMM, without USB or OBEX.

One request at a time. A missing or ambiguous reply permanently closes this
transport: callers must not retry a possibly executed mutation automatically.
"""
import argparse
import json
import os
from pathlib import Path
import selectors
import subprocess
import threading
import time
from launchservices_stdio import LaunchServicesProcess

from ram_loader_host import ROOT, RamPhone, allowed

HELPER = ROOT / 'build/bluetooth-control/W300 Control.app/Contents/MacOS/w300-control'


class AtCommandRejected(RuntimeError):
    """Complete AT ERROR received. No automatic retry; channel is still usable."""


class BluetoothRamSerial:
    def __init__(self, *, command=None, ready_timeout=200, query_timeout=10, cancelled=None):
        self.cancelled = cancelled or (lambda: False)
        self.closed = False
        self.ram_protocol_verified = False
        self.sequence = 0
        self.pending = bytearray()
        self.query_timeout = query_timeout
        self.lock = threading.Lock()
        self.selector = selectors.SelectSelector()
        self.process = None
        try:
            if command is None:
                self.process = LaunchServicesProcess(HELPER.parents[2], ['--workdir', str(ROOT)])
            else:
                self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                stderr=subprocess.DEVNULL, bufsize=0)
            self.selector.register(self.process.stdout, selectors.EVENT_READ)
            ready = self._read(ready_timeout)
            if ready != {'event': 'ready', 'transport': 'Bluetooth RFCOMM', 'audio': False}:
                raise RuntimeError('Bluetooth helper did not confirm the control channel: ' + str(ready))
            if hasattr(self.process, 'connected'): self.process.connected()
        except BaseException:
            self.close()
            raise

    def _read(self, timeout):
        deadline = time.monotonic() + timeout
        while b'\n' not in self.pending:
            if self.cancelled(): raise InterruptedError('Bluetooth connection cancelled')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Bluetooth control reply timed out; command not retried')
            if not self.selector.select(min(remaining, .1)): continue
            chunk = os.read(self.process.stdout.fileno(), 4096)
            if not chunk:
                raise EOFError('Bluetooth control helper closed')
            self.pending.extend(chunk)
            if len(self.pending) > 16384:
                raise ValueError('Bluetooth helper reply exceeds limit')
        line, _, rest = self.pending.partition(b'\n')
        self.pending = bytearray(rest)
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ValueError('Bluetooth helper reply is not an object')
        return obj

    def query(self, command):
        with self.lock:
            if self.closed:
                raise RuntimeError('Bluetooth transport closed; automatic retry refused')
            if not allowed(command):
                raise ValueError('Command outside resident RAM protocol')
            if command.startswith('AT*ECODEX=') and command != 'AT*ECODEX=0' and not self.ram_protocol_verified:
                raise RuntimeError('Identify the resident RAM protocol before use')
            try:
                reply = self._exchange({'command': command})
                response = reply.get('response')
                if set(reply) != {'id', 'response'} or not isinstance(response, str) or len(response) > 8192:
                    raise ValueError('Malformed Bluetooth response')
                ok = '\r\nOK\r\n' in response
                rejected = '\r\nERROR\r\n' in response
                if rejected and not ok:
                    raise AtCommandRejected('Phone rejected AT command; command not retried')
                if not ok or rejected:
                    raise ValueError('Bluetooth AT command not acknowledged')
                return response
            except AtCommandRejected:
                raise
            except BaseException:
                self.close()
                raise

    def _exchange(self, payload):
        self.sequence += 1
        body = json.dumps({'id': self.sequence, **payload}).encode()
        block_size = getattr(self.process, 'stdin_block_size', 0)
        if block_size:
            if len(body) >= block_size:
                raise ValueError('Local control request exceeds helper input block')
            body = body.ljust(block_size - 1, b' ')
        wire = body + b'\n'
        if self.process.stdin.write(wire) != len(wire):
            raise IOError('Incomplete local command write; command not retried')
        reply = self._read(self.query_timeout)
        if type(reply.get('id')) is not int or reply['id'] != self.sequence:
            raise ValueError('Bluetooth response ID mismatch; command not retried')
        if 'error' in reply:
            raise RuntimeError('Bluetooth request failed: ' + str(reply['error']))
        return reply

    def gateway(self, action):
        if action not in ('start', 'status', 'close'):
            raise ValueError('Invalid gateway action')
        with self.lock:
            if self.closed or not self.ram_protocol_verified:
                raise RuntimeError('Gateway requires an identified phone and live control channel')
            try:
                reply = self._exchange({'action': 'gateway_' + action})
                status = reply.get('gateway')
                if set(reply) != {'id', 'gateway'} or not isinstance(status, dict) or status.get('phase') not in (
                        'idle', 'discovering', 'connecting', 'connected', 'closing', 'closed', 'failed', 'disconnected'):
                    raise ValueError('Invalid gateway status')
                if status.get('audio_proven') is not False:
                    raise ValueError('Gateway control cannot prove SCO audio')
                return status
            except BaseException:
                self.close()
                raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.ram_protocol_verified = False
        if self.process is not None:
            if hasattr(self.process, 'prepare_close'): self.process.prepare_close()
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process.stdout.close()
        self.selector.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', action='store_true', help='Read state after verifying firmware and loader')
    args = parser.parse_args()
    with BluetoothRamSerial() as serial:
        phone = RamPhone(serial)
        phone.identify()
        result = {'transport': 'Bluetooth RFCOMM', 'loader_version': phone.version,
                  'flash_writes': False, 'obex_used': False}
        if args.state:
            result['state'] = phone.state()
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
