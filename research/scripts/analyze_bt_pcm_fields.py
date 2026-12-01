"""Map acquired controller ROM fields using isolated fake MMIO, then compare a live read.

No controller writes. Field names deliberately describe packed bits, not guessed
electrical units or pin directions. The first-channel clock path is not emulated.
"""
import argparse
import hashlib
import json
from pathlib import Path

from analyze_bt_pcm_registers import execute, ROOT, ROM


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--report', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    live = json.loads(args.report.read_text())
    offsets = (0, 2, 4, 10, 14, 20)
    destination = (2, 4, 10, 14)
    cases = 0
    # Exhaust every value of each field independently; changing both fields is
    # covered by the legacy sentinel cases below. Execute the acquired ROM,
    # never replace its implementation with a guessed register formula.
    for slot in range(4):
        for field8 in range(256):
            r = execute(1, slot, 0, field8=field8, field4=0, initial=0)
            expected = [0] * 16
            expected[0] = (1 << 9) | (1 << (slot + 3)) | (1 << (slot + 10))
            expected[destination[slot] // 2] = field8 << 8
            assert r['registers'] == expected, r
            cases += 1
        for field4 in range(16):
            r = execute(1, slot, 0, field8=0, field4=field4, initial=0)
            assert r['registers'][2] & 0xf0 == field4 << 4, r
            cases += 1
    for channel in range(3):
        for slot in range(4):
            for parameter in range(8):
                r = execute(parameter, slot, channel)
                regs = r['registers']
                assert regs[0] & 7 == parameter & 6
                assert regs[1] & 0xf0 == ((parameter ^ 1) & 1) * 0xf0
                assert regs[0] & (1 << 9)
                assert regs[2] & 0xf0 == 6 << 4
                assert regs[destination[slot] // 2] >> 8 == 0x35
                cases += 1
    measured = live['pcm_sco']['registers']
    with_local = live['pcm_sco_local_audio']['registers']
    candidate = execute(1, 0, 0, field8=1, field4=0, initial=0)
    modeled = {f'0x{offset:02x}': candidate['registers'][offset // 2] for offset in offsets}
    out = {
        'passed': True, 'cases': cases, 'hardware_writes': False,
        'ROM_function': '0xe3bd',
        'ROM_sha256': hashlib.sha256(ROM[0xe3bc:0xe5b8]).hexdigest(),
        'live_report': str(args.report.resolve()),
        'live_report_sha256': hashlib.sha256(args.report.read_bytes()).hexdigest(),
        'packed_channel_word': {'slot_bits': [0, 1], 'field8_bits': [2, 9], 'field4_bits': [10, 13]},
        'mapping': {'field8_high_byte_destination_by_slot': destination,
                    'field4': 'PCM+4 bits4..7',
                    'slot_enabled_bit': 'PCM+0 bit(slot+3), when cached enable is1',
                    'slot_flag_bit': 'PCM+0 bit(slot+10)'},
        'observed': measured, 'modeled': modeled,
        'local_audio_changes_controller_registers': measured != with_local,
        'consistent_candidate': {'parameter': 1, 'slot': 0, 'field8': 1, 'field4': 0,
                                 'registers_match': measured == modeled},
        'limits': ['Consistency is not unique reconstruction of all controller state.',
                   'First-channel clock functions and hardware-type3 path excluded.',
                   'Field units, PCM electrical direction and useful audio remain unproved.',
                   'Emulation does not identify which DSP FIFO is physically connected.']
    }
    args.output.write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
