"""Bounded mono codec <-> Bluetooth FIFO bridge; not a general DSP emulator.

Keep stock mono buffer accounting, pointer operations, ACKs and IRQ dispatch.
The two replacement loops use one Bluetooth readiness snapshot per <=8-sample
native batch. Forward conditional branches stay inside each RPTBLOCAL block.
Mode0 configures the proven BT slot; mode2 restores it. Modes other than1 never
touch BT FIFOs. Requires the same stopped-stream/mono guards as the p9 probe.
"""
import hashlib
import json
import struct
import subprocess

from build_dsp_pcm_monitor import ROOT, logical, port_read, store, fnv
from build_dsp_pcm_loopback import Code as LoopCode

OUT = ROOT / 'build/dsp-pcm-crossbridge-candidate'
DATA = tuple(range(0xde, 0xe6))
STATE = 0xe1


class Code(LoopCode):
    def mark(self, value):
        self.emit(b'\xe6\x31' + bytes([value]) + STATE.to_bytes(3, 'big'))

    def active(self, label, bit):
        self.emit(b'\xf0\x31\x00\x01' + STATE.to_bytes(3, 'big'))
        self.not_tc_short(label)
        if not getattr(self, 'trace_samples', False):
            self.emit(bytes.fromhex('764003b8'))
        self.emit(bytes.fromhex('dc61') + bytes([bit << 4, 0x99]))
        self.labels[label] = self.pc

    def repeat(self, name):
        self.refs.append((self.pc, name, 'repeat'))
        self.emit(bytes(2))

    def zero(self, name):
        self.refs.append((self.pc, name, 'ar1zero'))
        self.emit(bytes(4))

    def resolve(self):
        rest = []
        for pc, name, cond in self.refs:
            if cond == 'repeat':
                delta = self.labels[name] - (pc + 2)
                assert 0 <= delta < 60
                self.code[pc:pc+2] = bytes([0x4a, 0x80 | delta])
            elif cond == 'ar1zero':
                self.code[pc:pc+4] = b'\x6d\x09' + struct.pack('>h', self.labels[name] - (pc+4))
            else:
                rest.append((pc, name, cond))
        self.refs = rest
        super().resolve()


def model(code, ports, mem, *, start=0x102, pointers=None, buffers=None):
    """Execute emitted subset, with explicit linear native buffer semantics.

    No DSP pipeline/cache/IRQ/circular-addressing or codec model is claimed.
    The stock pointer instruction sequences are checked independently below.
    """
    pc = start
    ar1 = ar2 = 0
    # Both stock mono entry paths arrive with AR3=0x4003 (at0x38a/0x225).
    ar3 = 0x4003 if start in (0x162,0x2bd) else 0
    tc = False
    brc = 0
    repeat = None
    pointers = dict(pointers or {0x2b84: 0x5000, 0x2b80: 0x6000})
    buffers = dict(buffers or {})
    writes, reads, trace = [], [], []
    for _ in range(500):
        if pc in (0x38a, 0x1ec, 0x351):
            return dict(memory=mem, writes=writes, reads=reads, trace=trace,
                        pointers=pointers, buffers=buffers, return_pc=pc)
        old = pc
        trace.append(pc)
        b = code[pc:pc+9]
        if b[:2] == b'\xf0\x31':
            tc = mem[int.from_bytes(b[4:7], 'big')] == int.from_bytes(b[2:4], 'big'); pc += 7
        elif b[0] == 0x6d:
            take = tc if b[1] == 0x64 else ar1 == 0 if b[1] == 9 else ar1 != 0
            pc += 4 + (int.from_bytes(b[2:4], 'big', signed=True) if take else 0)
        elif b[:2] == b'\x04\x74':
            pc += 3 + (int.from_bytes(b[2:3], 'big', signed=True) if not tc else 0)
        elif b[0] == 6:
            pc += 3 + int.from_bytes(b[1:3], 'big', signed=True)
        elif b[0] == 0x76 and b[3] == 0xb8:
            ar3 = int.from_bytes(b[1:3], 'big'); pc += 4
        elif b[:2] == b'\xdc\x61' and b[3] == 0x99:
            tc = bool(ports[ar3] & (1 << (b[2] >> 4))); pc += 4
        elif b[:3] == b'\xa9\x61\x99':
            ar1 = ports[ar3].pop(0) if ar3 in (0x401a, 0x401b) else ports[ar3]
            reads.append((ar3, ar1)); pc += 3
        elif b[:2] == b'\xfb\x61' and b[4] == 0x9a:
            assert ar3 in (0x4007, 0x4008)
            ports[ar3] = int.from_bytes(b[2:4], 'big'); writes.append((ar3, ports[ar3])); pc += 5
        elif b[:3] == b'\xc9\x61\x9a':
            assert ar3 in (0x4016, 0x4017)
            ports[ar3].append(ar1); writes.append((ar3, ar1)); pc += 3
        elif b[:2] == b'\xc9\x31':
            mem[int.from_bytes(b[2:5], 'big')] = ar1; pc += 5
        elif b[:2] == b'\xe6\x31':
            mem[int.from_bytes(b[3:6], 'big')] = b[2]; pc += 6
        elif b[:2] == b'\xa9\x31':
            ar1 = mem[int.from_bytes(b[2:5], 'big')]; pc += 5
        elif b[:2] == b'\x42\x19':
            ar1 = (ar1 - 1) & 65535; pc += 2
        elif b[:2] == b'\x52\x9e':
            brc = ar1; pc += 2
        elif b[0] == 0x4a and b[1] & 128:
            repeat = (pc+2, pc+2+(b[1] & 127)); pc += 2
        elif b[:3] == b'\xed\x31\xbf':
            ar3 = pointers[int.from_bytes(b[3:6], 'big')]; pc += 6
        elif b[:2] == b'\xa9\x63':
            ar1 = buffers[ar3]; ar3 += 1; pc += 2
        elif b[:3] == b'\xeb\x31\xb5':
            pointers[int.from_bytes(b[3:6], 'big')] = ar3; pc += 6
        elif b[:3] == b'\xed\x31\xaf':
            ar2 = pointers[int.from_bytes(b[3:6], 'big')]; pc += 6
        elif b[:3] == b'\xec\x41\xbe':
            ar3 = ar2; pc += 3
        elif b[:2] == b'\xb4\x63':
            ar3 += 1; pc += 2
        elif b[:2] == b'\xc9\x41':
            buffers[ar2] = ar1; pc += 2
        else:
            raise AssertionError((hex(pc), b.hex()))
        if repeat and old == repeat[1]:
            if brc:
                brc -= 1; pc = repeat[0]
            else:
                repeat = None
    raise AssertionError('Crossbridge subset exceeded bounded execution')


def main(*, trace_samples=False, mic_tail=False):
    assert not (trace_samples and mic_tail)
    OUT = ROOT / ('build/dsp-pcm-mic-tail-candidate' if mic_tail else 'build/dsp-pcm-crossbridge-trace-candidate' if trace_samples else 'build/dsp-pcm-crossbridge-candidate')
    image = (ROOT/'build/dsp-images/443e66cc.bin').read_bytes()
    o = logical(image)
    assert fnv(image[0x100:0x400]) == 0x68b5b0d8
    c = Code(o)
    c.trace_samples = trace_samples
    assert o[0x38a:0x38e] == o[0x225:0x229] == bytes.fromhex('764003b8')
    c.labels.update(return_irq=0x38a, return_tx=0x1ec, return_rx=0x1c4 if mic_tail else 0x351, final_return_rx=0x351)
    c.at(0x102, 'entry'); c.jump('dispatch')
    # Local TX: consume the original output buffer even when substituting BT.
    c.at(0x162, 'tx'); c.active('tx_count', 0)
    c.emit(o[0x162:0x16b]); c.repeat('tx_last')
    c.emit(o[0x16d:0x17b])
    c.not_tc_short('tx_output'); c.emit(port_read(0x401a))
    if trace_samples: c.emit(store(0xe2))
    c.labels['tx_output'] = c.pc; c.emit(bytes.fromhex('764017b8'))
    c.labels['tx_last'] = c.pc; c.emit(bytes.fromhex('c9619a')); c.jump('return_tx')
    assert c.pc == (0x1a2 if trace_samples else 0x1a1)
    c.labels['guard'] = c.pc
    c.emit(port_read(0x4007)); c.nonzero('refuse')
    c.emit(port_read(0x4008)); c.nonzero('refuse'); c.jump('initialize')
    assert c.pc == (0x1bb if trace_samples else 0x1ba)
    c.code[0x1bc:0x1cc] = bytes(16)
    if trace_samples: c.code[0x1c4:0x1c8] = bytes.fromhex("a55a5aa5")
    if mic_tail:
        c.code[0x1bc:0x1be] = bytes.fromhex('5aa5')
        c.at(0x1c4,'mic_trace'); c.emit(store(0xde)); c.jump('final_return_rx')
        assert c.pc == 0x1cc
    c.at(0x1cc, 'dispatch')
    c.equal(STATE, 2, 'restore')
    c.emit(b'\xa9\x31' + STATE.to_bytes(3, 'big')); c.zero('guard'); c.jump('return_irq')
    c.labels['refuse'] = c.pc; c.mark(4); c.jump('return_irq')
    assert c.pc == 0x1ec
    # Local RX: preserve the native capture buffer as well as feeding BT TX.
    c.at(0x2bd, 'rx'); c.active('rx_count', 3)
    c.emit(o[0x2bd:0x2c6]); c.repeat('rx_last')
    c.emit(o[0x2c8:0x2e0])
    if trace_samples: c.emit(store(0xe3))
    c.not_tc_short('rx_last'); c.emit(bytes.fromhex('764016b8c9619a'))
    c.labels['rx_last'] = c.pc; c.emit(bytes.fromhex('c941')); c.jump('return_rx')
    assert c.pc == (0x302 if trace_samples else 0x301)
    c.labels['initialize'] = c.pc
    c.port_write(0x4007, 0x3000); c.port_write(0x4008, 0x1010); c.mark(1)
    c.labels['snapshot'] = c.pc
    for port, word in ((0x4007, 0xdf), (0x4008, 0xe0)):
        c.emit(port_read(port) + store(word))
    c.jump('return_irq')
    c.labels['restore'] = c.pc
    c.port_write(0x4007, 0); c.port_write(0x4008, 0); c.mark(3); c.jump('snapshot')
    assert c.pc == (0x350 if trace_samples else 0x34f)
    c.resolve()
    # All original path gates, max-eight batch calculation, buffer accounting,
    # RX-only behavior, native ACKs, dispatch and stack epilog remain unchanged.
    for lo, hi in ((0x100,0x102),(0x105,0x162),(0x1ec,0x2bd),(0x351,0x400)):
        assert c.code[lo:hi] == o[lo:hi]
    old = image[0x100:0x400]; new = bytes(logical(c.code)[0x100:0x400])
    pairs = []
    for i in range(0, len(old), 4):
        if old[i:i+4] != new[i:i+4]:
            a,b = struct.unpack_from('<HH', old, i); d,e = struct.unpack_from('<HH', new, i)
            pairs.append(dict(word=0x80+i//2, before=a<<16|b, after=d<<16|e))
    OUT.mkdir(exist_ok=True)
    for name, data in (('image.bin',logical(c.code)),('original.bin',old),('monitor.bin',new)):
        (OUT/name).write_bytes(data)
    decoded = ''.join(subprocess.check_output([str(ROOT/'build/dsp-images/c55-disasm'),
        str(OUT/'image.bin'),hex(start),str(count),'1','1'],text=True)
        for start,count in (((0x1c4,8),) if mic_tail else ()) + ((0x162,0x59 if trace_samples else 0x58),(0x1cc,0x20),(0x2bd,0x93 if trace_samples else 0x92)))
    assert 'invalid' not in decoded
    (OUT/'crossbridge.c55x.txt').write_text(decoded)
    header = [f'#define PCM_MONITOR_PAIRS {len(pairs)}u',f'#define PCM_MONITOR_FNV 0x{fnv(new):08x}u',
              'static const u32 pcm_monitor_edits[][3]={']
    header += ['{0x%x,0x%08x,0x%08x},'%(p['word'],p['before'],p['after']) for p in pairs]+['};']
    header += ['#ifdef CODEX_DSP_SPLIT', 'static const u32 pcm_original_words[]={']
    header += ['0x%08xu,' % ((a << 16) | b) for a,b in struct.iter_unpack('<HH', old)]
    header += ['};', '#endif']
    (OUT/'pcm_monitor_image.h').write_text('\n'.join(header)+'\n')
    report = dict(hardware_executed=False,full_DSP_emulation=False,labels=c.labels,
        changed_pairs=pairs,candidate_FNV=fnv(new),candidate_sha256=hashlib.sha256(new).hexdigest(),
        data_words=DATA,state_word=STATE,native_buffer_accounting_unchanged=True,
        mic_tail=mic_tail, trace_samples=trace_samples, trace_words={'BT_RX':0xe2,'local_RX':0xe3} if trace_samples else {},
        native_AR3_provenance=['0x38a: mov4003,ar3 before TX readiness and count path','0x225: mov4003,ar3 before RX readiness and count path'],
        routes={'BT_RX_401a':'local_TX_4017','local_RX_401b':'BT_TX_4016'},
        native_RX_buffer_preserved=True,native_TX_buffer_consumed=True,
        require_mono=True,require_local_active_flags=0x10001,
        primary_reference='https://www.ti.com/lit/ug/spru374g/spru374g.pdf',
        reference_sections=['5-398..5-400: forward BCC inside RPTBLOCAL; BRC0+1; final instruction address'],
        limitations=['No full DSP execution/pipeline/cache or codec model','No hardware or acoustic verification'])
    (ROOT/('research/w300-dsp-pcm-mic-tail-candidate.json' if mic_tail else 'research/w300-dsp-pcm-crossbridge-trace-candidate.json' if trace_samples else 'research/w300-dsp-pcm-crossbridge-candidate.json')).write_text(json.dumps(report,indent=2)+'\n')
    print(len(pairs),'fixed pairs; crossbridge candidate NOT installed')
    return c.code, report


if __name__ == '__main__':
    main()
