"""Uninstalled mono-only four-sample BT RX capture with fixed absolute stores.

No TX FIFO writes, indirect destination pointer, repeat loop or address-mode
changes. One batch per installation, then wait for an explicit IO rollback.
The fixed-instruction model is not a full DSP/hardware emulator.
"""
import hashlib
import json
import struct
import subprocess

from build_dsp_pcm_monitor import ROOT, logical, port_read, store, fnv
from build_dsp_pcm_loopback import Code as LoopbackCode

OUT = ROOT / 'build/dsp-pcm-capture-candidate'
DATA = tuple(range(0xd4, 0xdc))
STATE = 0xd7
SAMPLES = tuple(range(0xd8, 0xdc))


class Code(LoopbackCode):
    def mark(self, value):
        self.emit(b'\xe6\x31' + bytes([value]) + STATE.to_bytes(3, 'big'))

    def zero(self, name):
        self.refs.append((self.pc, name, 'zero'))
        self.emit(bytes(4))

    def nonzero_short(self, name):
        self.refs.append((self.pc, name, 'nonzero_short'))
        self.emit(bytes(3))

    def port_zero(self, port):
        self.emit(b'\x76' + struct.pack('>H', port) + b'\xb8\xe6\x61\x00\x9a')

    def resolve(self):
        remaining = []
        for pc, name, condition in self.refs:
            if condition == 'zero':
                self.code[pc:pc+4] = b'\x6d\x09' + struct.pack('>h', self.labels[name] - pc - 4)
            elif condition == 'nonzero_short':
                self.code[pc:pc+3] = b'\x04\x19' + struct.pack('b', self.labels[name] - pc - 3)
            else:
                remaining.append((pc, name, condition))
        self.refs = remaining
        super().resolve()


def model(code, ports, mem):
    pc = 0x185
    ar1 = ar3 = 0
    tc = False
    writes, reads, trace, stores = [], [], [], []
    for _ in range(80):
        if pc == 0x38a:
            return dict(memory=mem, writes=writes, FIFO_reads=reads, trace=trace, stores=stores)
        trace.append(pc)
        b = code[pc:pc+9]
        if b[:2] == b'\xa9\x31':
            ar1 = mem[int.from_bytes(b[2:5], 'big')]
            pc += 5
        elif b[:2] == b'\x42\x19':
            ar1 = (ar1 - 1) & 65535
            pc += 2
        elif b[0] == 0x6d and b[1] == 9:
            pc += 4 + (int.from_bytes(b[2:4], 'big', signed=True) if ar1 == 0 else 0)
        elif b[0] == 4 and b[1] in (0x19, 0x74):
            take = ar1 != 0 if b[1] == 0x19 else not tc
            pc += 3 + (int.from_bytes(b[2:3], 'big', signed=True) if take else 0)
        elif b[0] == 6:
            pc += 3 + int.from_bytes(b[1:3], 'big', signed=True)
        elif b[0] == 0x76 and b[3] == 0xb8:
            ar3 = int.from_bytes(b[1:3], 'big')
            pc += 4
        elif b[:4] == b'\xdc\x61\x00\x99':
            assert ar3 == 0x4003
            tc = bool(ports[ar3] & 1)
            pc += 4
        elif b[:3] == b'\xa9\x61\x99':
            if ar3 == 0x401a:
                ar1 = ports[ar3].pop(0)
                reads.append(ar1)
            else:
                assert ar3 in (0x4007, 0x4008)
                ar1 = ports[ar3]
            pc += 3
        elif b[:2] == b'\xfb\x61' and b[4] == 0x9a:
            assert ar3 in (0x4007, 0x4008)
            ports[ar3] = int.from_bytes(b[2:4], 'big')
            writes.append((ar3, ports[ar3]))
            pc += 5
        elif b[:4] == b'\xe6\x61\x00\x9a':
            assert ar3 in (0x4007, 0x4008)
            ports[ar3] = 0
            writes.append((ar3, 0))
            pc += 4
        elif b[:2] == b'\xc9\x31':
            word = int.from_bytes(b[2:5], 'big')
            assert word in DATA
            mem[word] = ar1
            stores.append(word)
            pc += 5
        elif b[:2] == b'\xe6\x31':
            word = int.from_bytes(b[3:6], 'big')
            assert word == STATE
            mem[word] = b[2]
            stores.append(word)
            pc += 6
        elif b[:4] == b'\xf7\x31\x00\x01':
            word = int.from_bytes(b[4:7], 'big')
            assert word == 0xd4
            mem[word] = (mem[word] + 1) & 65535
            stores.append(word)
            pc += 7
        else:
            raise AssertionError((hex(pc), b.hex()))
    raise AssertionError('Capture failed to return within instruction bound')


def main(*, rolling=False):
    output = ROOT / 'build/dsp-pcm-rolling-candidate' if rolling else OUT
    image = (ROOT / 'build/dsp-images/443e66cc.bin').read_bytes()
    original = logical(image)
    provenance = ((0x13f, 'a931002e30'), (0x15e, '6d09008a'),
                  (0x167, '4219'), (0x14c, '041975'),
                  (0x2ad, 'e661009a'), (0x2d9, '76401bb8a96199'),
                  (0x201, 'c931002b83'), (0x124ed, 'f7610001'))
    for address, hexbytes in provenance:
        b = bytes.fromhex(hexbytes)
        assert original[address:address+len(b)] == b, hex(address)
    c = Code(original)
    c.labels['return'] = 0x38a
    c.at(0x102, 'entry'); c.jump('dispatch')
    c.at(0x185, 'dispatch')
    c.emit(b'\xa9\x31' + STATE.to_bytes(3, 'big'))
    c.zero('guard')
    c.emit(bytes.fromhex('4219')); c.zero('capture')
    c.emit(bytes.fromhex('4219')); c.zero('restore')
    c.labels['return_trampoline'] = c.pc; c.jump('return')
    c.labels['guard'] = c.pc
    c.emit(port_read(0x4007)); c.jump('guard_second')
    assert c.pc == 0x1a7
    c.code[0x1a8:0x1b8] = bytes(16)
    c.at(0x1b8, 'capture')
    c.emit(bytes.fromhex('764003b8dc610099'))
    c.not_tc_short('return_trampoline')
    c.emit(bytes.fromhex('76401ab8'))
    for word in SAMPLES:
        c.emit(bytes.fromhex('a96199') + store(word))
    c.jump('captured')
    assert c.pc == 0x1ea
    c.at(0x2e5, 'guard_second')
    c.nonzero_short('refuse'); c.emit(port_read(0x4008)); c.nonzero_short('refuse')
    c.labels['initialize'] = c.pc
    c.port_write(0x4007, 0x3000); c.port_write(0x4008, 0x1010)
    c.mark(1); c.jump('snapshot')
    c.labels['captured'] = c.pc
    if rolling:
        # Absolute counter replaces the one-shot marker. No pointer or status
        # register changes. The ARM transaction stops both streams after40ms.
        c.emit(bytes.fromhex('f73100010000d4'))
    else:
        c.mark(5)
    c.labels['snapshot'] = c.pc
    for port, word in ((0x4007, 0xd5), (0x4008, 0xd6)):
        c.emit(port_read(port) + store(word))
    c.jump('return')
    c.labels['restore'] = c.pc
    c.port_zero(0x4007); c.port_zero(0x4008); c.mark(3); c.jump('snapshot')
    c.labels['refuse'] = c.pc; c.mark(4); c.jump('return')
    assert c.pc == (0x351 if rolling else 0x350)
    c.resolve()
    for lo, hi in ((0x105, 0x185), (0x1ec, 0x2e5), (0x351, 0x400)):
        assert c.code[lo:hi] == original[lo:hi]
    cases = []
    values = [0, 1, 0x8000, 0xffff, 1234, 0xabcd, 0x7fff, 0x5678]
    for state in (0, 1, 2, 3, 4, 5, 0xffff):
        for ready in (0, 1, 8, 9):
            for p7, p8 in ((0, 0), (0x3000, 0x1010), (1, 0), (0, 1)):
                mem = {word: 0 for word in DATA}; mem[STATE] = state
                ports = {0x4003: ready, 0x4007: p7, 0x4008: p8, 0x401a: list(values)}
                v = model(c.code, ports, mem)
                captured = state == 1 and bool(ready & 1)
                assert v['FIFO_reads'] == (values[:4] if captured else [])
                if captured:
                    assert [mem[w] for w in SAMPLES] == values[:4]
                    again = model(c.code, ports, mem)
                    if rolling:
                        assert mem[STATE] == 1 and mem[0xd4] == 2
                        assert again['FIFO_reads'] == values[4:] and not again['writes']
                        assert [mem[w] for w in SAMPLES] == values[4:]
                    else:
                        assert mem[STATE] == 5
                        assert not again['FIFO_reads'] and not again['writes']
                if state == 0:
                    assert mem[STATE] == (4 if p7 or p8 else 1)
                    assert bool(v['writes']) == (p7 == p8 == 0)
                if state == 2:
                    assert mem[STATE] == 3 and mem[0xd5] == mem[0xd6] == 0
                assert all(port in (0x4007, 0x4008) for port, _ in v['writes'])
                cases.append(dict(state=state, status=ready, config_before=[p7, p8],
                                  state_after=mem[STATE], reads=v['FIFO_reads'], writes=v['writes']))
    old = image[0x100:0x400]
    new = bytes(logical(c.code)[0x100:0x400])
    pairs = []
    for i in range(0, len(old), 4):
        if old[i:i+4] != new[i:i+4]:
            a, b = struct.unpack_from('<HH', old, i)
            d, e = struct.unpack_from('<HH', new, i)
            pairs.append(dict(word=0x80+i//2, before=a << 16 | b, after=d << 16 | e))
    assert all(word in [p['word'] for p in pairs] for word in (0xd4, 0xd6, 0xd8, 0xda))
    if rolling:
        # Model the complete init/capture/no-data/restore lifecycle and ensure
        # a later batch replaces initial FIFO contents. No hardware timing claim.
        mem = {word: 0 for word in DATA}
        ports = {0x4003: 1, 0x4007: 0, 0x4008: 0, 0x401a: []}
        model(c.code, ports, mem)
        for batch in range(32):
            ports[0x401a] = [(batch*4+i) & 65535 for i in range(4)]
            model(c.code, ports, mem)
            assert mem[0xd4] == batch+1
        assert [mem[w] for w in SAMPLES] == [124,125,126,127]
        ports[0x4003] = 0
        model(c.code, ports, mem); assert mem[0xd4] == 32
        mem[STATE] = 2
        model(c.code, ports, mem); assert mem[STATE] == 3
        ports[0x4003] = 1
        v = model(c.code, ports, mem)
        assert not v['FIFO_reads'] and not v['writes'] and mem[0xd4] == 32
    output.mkdir(exist_ok=True)
    (output/'image.bin').write_bytes(logical(c.code))
    (output/'original.bin').write_bytes(old); (output/'monitor.bin').write_bytes(new)
    decoded = ''.join(subprocess.check_output([
        str(ROOT/'build/dsp-images/c55-disasm'), str(output/'image.bin'),
        hex(start), str(count), '1', '1'], text=True)
        for start, count in ((0x185, 34), (0x1b8, 50), (0x2e5, 108 if rolling else 107)))
    assert 'invalid' not in decoded
    (output/'capture.c55x.txt').write_text(decoded)
    header = [f'#define PCM_MONITOR_PAIRS {len(pairs)}u',
              f'#define PCM_MONITOR_FNV 0x{fnv(new):08x}u',
              'static const u32 pcm_monitor_edits[][3]={']
    header += ['{0x%x,0x%08x,0x%08x},' % (p['word'], p['before'], p['after']) for p in pairs]
    (output/'pcm_monitor_image.h').write_text('\n'.join(header+['};'])+'\n')
    report = dict(installed=False, hardware_executed=False, full_DSP_emulation=False,
                  cases=len(cases), model_cases=cases, labels=c.labels, changed_pairs=pairs,
                  data_words=DATA, sample_words=SAMPLES, state_word=STATE,
                  candidate_FNV=fnv(new), candidate_sha256=hashlib.sha256(new).hexdigest(),
                  TX_FIFO_writes=False, local_FIFO_code_unchanged=True,
                  indirect_sample_stores=False, status_register_changes=(["CARRY", "ACOV0"] if rolling else []),
                  rolling_capture=rolling, counter_word=0xd4 if rolling else None,
                  remaining=['ARM transaction must verify capture mode and original configuration.',
                             'New one-shot worker/bridge and fault tests required before installation.'])
    name = 'rolling' if rolling else 'capture'
    (ROOT/f'research/w300-dsp-pcm-{name}-candidate.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'{len(pairs)} fixed pairs; {len(cases)} model cases; NOT installed')


if __name__ == '__main__':
    main()
