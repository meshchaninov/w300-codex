"""Regression cases for byte order and operand boundaries used in DSP analysis."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT/'build/dsp-images/c55-disasm'


def main():
    cases = 0
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)/'words.bin'

        def decode(data, arms=1, off=0, length=None):
            logical = bytes.fromhex(data)
            if len(logical) & 1:
                logical += b'\x20'
            raw = bytearray(logical)
            raw[0::2], raw[1::2] = raw[1::2], raw[0::2]
            p.write_bytes(raw)
            return subprocess.check_output([str(EXE), str(p), str(off),
                                            str(len(raw)-off if length is None else length),
                                            '1', str(arms)], text=True)

        # Real firmware operands a9b3..a9bf: AR5 + 1..7 in control mode.
        for k in range(1, 8):
            text = decode(f'a9{0xb1+2*k:02x}4804')
            assert f'*ar5(short(#{k}))' in text and '000002' in text and 'ret' in text
            cases += 1
        assert '*(ar5 + t1)' in decode('a9b34804', 0)
        cases += 1
        for data, qualifier, next_pc in [('f5968000984804', 'mmap', 5),
                                          ('a961994804', 'port-read', 3),
                                          ('c9619a4804', 'port-write', 3)]:
            text = decode(data)
            assert f'qualifier={qualifier}' in text and f'{next_pc:06x}' in text
            assert 'invalid' not in text
            cases += 1
        assert 'bset #8, ar2' in decode('ec10a04804')
        assert 'bset #11, ar2' in decode('ec16a04804')
        cases += 2
        # Odd DSP byte start must still swap physical aligned 16-bit words.
        text = decode('20a9b34804', off=1, length=4)
        assert text.startswith('000001  a9b3') and '000003  4804' in text
        cases += 1
    print(f'{cases} C55x adapter cases passed; no device access')


if __name__ == '__main__':
    main()
