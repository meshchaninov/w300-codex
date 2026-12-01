"""Read-only SCO entry-point inventory for the original W300 R4EA031 MAIN.

No phone access. Addresses are research evidence, not callable ABI declarations.
"""
import hashlib
import json
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x44140000


def main():
    firmware = ROOT / 'firmware/original/W300_R4EA031_MAIN_GENERIC_JE_RED49.mbn'
    assert hashlib.sha256(firmware.read_bytes()).hexdigest() == (
        'a0a99ed8ef6e9dbdfa709a5d3458330152ece1dfb673d704fd218a41bac1e4f7'
    ), 'Unexpected source MAIN'
    raw = (ROOT / 'build/main.raw').read_bytes()

    def word(address):
        return struct.unpack_from('<I', raw, address - BASE)[0]

    entries = []
    for slot, name, expected, kind in (
        (0x443CFB64, 'SCO_AcceptSetParams', 0x44941089, 'unverified_control_handler'),
        (0x443CFB74, 'SCO_Connect', 0x449410E5, 'unverified_control_handler'),
        (0x443CFB84, 'SCO_Disconnect', 0x44941179, 'unverified_control_handler'),
        (0x443CF574, 'HCI_Ericsson_Set_SCO_Data_Path', 0x44942311, 'diagnostic_stub'),
        (0x443CF584, 'HCI_Ericsson_Test_SCO_Send', 0x44942325, 'diagnostic_stub'),
    ):
        string = word(slot) - BASE
        assert raw[string:].split(b'\0', 1)[0].decode() == name
        assert word(slot + 4) == expected
        entries.append(dict(name=name, table_slot=hex(slot), thumb_entry=hex(expected),
                            classification=kind, abi_verified=False))

    # Both vendor command handlers load the "needs to be ported" message
    # and branch to the same output routine; neither sets an audio route.
    for address, expected in (
        (0x44942310, '00b502480068024990e7'),
        (0x44942324, '00b502480068024986e7'),
        (0x4494223C, 'daf250fa00bd'),
    ):
        content = bytes.fromhex(expected)
        assert raw[address - BASE:address - BASE + len(content)] == content

    out = ROOT / 'research/w300-sco-entrypoints.json'
    report = dict(
        raw_sha256=hashlib.sha256(raw).hexdigest(), firmware='W300 R4EA031 GENERIC_JE',
        entries=entries, signal_handler_candidate='0x449739a9',
        signal_handler_name_literal='0x44973b90',
        caveats=[
            'Static evidence only; none of these functions was called on the phone.',
            'Control handlers are not PCM capture/playback interfaces.',
            'No verified HF-role service registration or microphone/earpiece SCO routing.',
            'No stock Bluetooth stack replacement or firmware patch produced.',
        ],
    )
    out.write_text(json.dumps(report, indent=2) + '\n')
    disassembly = subprocess.check_output([
        'arm-none-eabi-objdump', '-D', '-b', 'binary', '-marm', '-Mforce-thumb',
        '--adjust-vma=0x44140000', '--start-address=0x44942310',
        '--stop-address=0x44942338', str(ROOT / 'build/main.raw'),
    ], text=True)
    (ROOT / 'research/w300-sco-stubs-disassembly.txt').write_text(disassembly)
    print(f'Checked {len(entries)} command entries and two SCO diagnostic stubs; {out.name}')


if __name__ == '__main__':
    main()
