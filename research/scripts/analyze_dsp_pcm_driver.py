"""Byte-checked static PCM driver analysis from extracted original DSP code.

No device access and no DSP emulation. Unknown bytes are rejected, including
at instruction operands. Output distinguishes observed instructions from the
unverified physical interpretation of the PCM bus.
"""
import hashlib
import json
import re
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/dsp-images'


def main():
    index = json.loads((OUT / 'index.json').read_text())
    row = index['images'][0]
    raw = (OUT / '443e66cc.bin').read_bytes()
    valid = (OUT / '443e66cc.valid').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == row['sha256']
    code = bytearray(raw)
    code[0::2], code[1::2] = code[1::2], code[0::2]

    def take(start, size):
        assert len(valid[start:start + size]) == size
        assert all(valid[start:start + size]), hex(start)
        return bytes(code[start:start + size])

    def check(start, value):
        expect = bytes.fromhex(value)
        assert take(start, len(expect)) == expect, hex(start)

    check(0x10219, 'f596800098')  # mmap(ST2_55) |= 0x8000: ARMS=1
    check(0x546, '50d5760800a8ec01dea9a1129ca051e550f56d6400aa')
    check(0x55c, '6c015926eca18e6c0159713d04')
    check(0x15971, '224651666696ec31be002e2c4c15800594')
    check(0x159eb, '764000b8a931002e2d7dfffe09c0619a')
    check(0x15ae9, '76401eb85062e661019a4804')
    check(0x13cca, '7c00015a6c013855')
    check(0x13cfd, '7c00015a6c01390e')
    check(0x17b, '764017b8c9619a')  # local mono transmit FIFO
    check(0x1e5, '764016b8c9619a')  # BT-recipe transmit FIFO
    check(0x2d9, '76401bb8a96199')  # local receive FIFO
    check(0x348, '76401ab8a96199')  # BT-recipe receive FIFO
    assert struct.unpack_from('<HH', raw, 2*0xb10c) == (0, 0x100)
    name = ''.join(chr(struct.unpack_from('<H', raw, 2*w)[0]) for w in range(0xb1c4, 0xb1c4+len('Pcmif_InterruptFunc\0')))
    assert name == 'Pcmif_InterruptFunc\0'

    # mov #I/O-address,ar3; mov *(config-field),ar1; mov ar1,port(*ar3)
    mapping = []
    driver = take(0x15971, 0x15af5 - 0x15971)
    pattern = re.compile(b'\x76(\x40.)\xb8\xa9\x31\x00(..)\xc9\x61\x9a', re.DOTALL)
    for match in pattern.finditer(driver):
        port = int.from_bytes(match[1], 'big')
        field = int.from_bytes(match[2], 'big')
        mapping.append({'instruction': hex(0x15971 + match.start()),
                        'IO_word_address': hex(port),
                        'config_word_address': hex(field),
                        'packet_word': field - 0x2e2c,
                        'ARM_recipe_word': field - 0x2e2d})
    assert len(mapping) == 15
    assert [int(x['IO_word_address'], 16) for x in mapping] == list(range(0x4005, 0x400d)) + list(range(0x400f, 0x4016))

    signal_targets = {}
    for word in range(0xb3d2, 0xb3e2, 2):
        assert all(valid[2*word:2*word+4])
        hi, lo = struct.unpack_from('<HH', raw, 2*word)
        signal_targets[hex(0x701+(word-0xb3d2)//2)] = hex(hi << 16 | lo)
    assert signal_targets['0x701'] == '0x82a'
    assert signal_targets['0x703'] == '0x809'
    assert signal_targets['0x708'] == '0x71e'

    fragments = [('pcm-interrupt', 0x100, 0x2d6),
                 ('pcm-config', 0x15971, 0x184),
                 ('pcm-control', 0x16f0c, 0x10d),
                 ('pcm-packet', 0x546, 0xd6),
                 ('mixer-source-sink', 0x13c63, 0xee),
                 ('pcm-connect', 0x13d4, 0xe2)]
    for name, addr, length in fragments:
        take(addr, length)
        result = subprocess.run([str(OUT / 'c55-disasm'), str(OUT / '443e66cc.bin'),
                                 hex(addr), str(length), '1', '1'], check=True, capture_output=True, text=True)
        (OUT / (name + '.c55x.txt')).write_text(result.stdout)

    recipes = json.loads((ROOT/'research/w300-auc-config-recipes.json').read_text())['recipes']
    examples = []
    for mode in (0, 1, 8):
        recipe = next(x['u16'] for x in recipes if x['mode'] == mode)
        examples.append({'ARM_recipe_mode': mode,
                         'IO_register_values': {x['IO_word_address']: hex(recipe[x['ARM_recipe_word']]) for x in mapping},
                         'control_4000_before_start': hex(recipe[0] & 0xfffe),
                         'driver_bank_selector_2e30': hex(recipe[3])})
    report = {
        'MAIN_sha256': index['MAIN_sha256'], 'DSP_image_sha256': row['sha256'],
        'hardware_executed': False, 'DSP_instructions_emulated': False,
        'method': 'Static original-byte checks, extracted-image validity checks, partial C55x disassembly',
        'ARM_loader_validation': 'scripts/extract_dsp_images.py executed original loader for all346sections',
        'DSP_program_module_selector': {'0':'44582728','1':'445b2fa6','2':'443e66cc','3':'44599ed6','4':'445a9a10','5':'445a0976','9':'443e66cc','12':'4458d662'},
        'current_handset_DSP_module_read': False,
        '0800_handler': '0x000546', '0800_apply': '0x015971',
        'config_copy': {'words': 22, 'destination_DSP_word':'0x2e2c', 'includes_opcode':True,
                        'recipe_words_used':21,'ARM_recipe_trailing_word_not_copied':21},
        'register_mapping': mapping, 'recipe_examples': examples,
        '0902_0904_third_field': {'0':'disconnect', '1':'connect physical index0', '2':'connect physical index1',
                                 'source_channel_count':7,'sink_channel_count':5,
                                 'warning':'Indices do not establish microphone/Bluetooth mapping; may be stereo channels'},
        '070x_dispatch': signal_targets,
        'driver_exclusivity': {
            'selector':'cached recipe word3 at DSP word2e30',
            'source_start_16f0c': {'zero':'IO4005 bit8; flag2e44=1','nonzero':'IO4005 bit0; flag2e42=1'},
            'sink_start_16f46': {'zero':'IO4005 bit11; flag2e45=1','nonzero':'IO4005 bit3; flag2e43=1'},
            'finding':'Stock start helpers choose one bank from global config. Combining two recipes alone does not enable both banks.'},
        'PCM_interrupt': {
            'function':'0x100', 'descriptor_function_pointer_DSP_word':'0xb10c',
            'descriptor_name':'Pcmif_InterruptFunc', 'descriptor_name_DSP_word':'0xb1c4',
            'same_global_bank_selector':'0x2e30',
            'local_recipe_bank': {'RX_FIFO':'0x401b', 'TX_FIFO':'0x4017', 'stereo_second_TX':'0x4018', 'RX_status_bit':8,'TX_status_bit':11},
            'BT_recipe_bank': {'RX_FIFO':'0x401a', 'TX_FIFO':'0x4016', 'RX_status_bit':0,'TX_status_bit':3},
            'status_and_ack_IO':'0x4003','stock_ack_value':'0xffff',
            'stock_max_samples_per_burst':8,
            'shared_RX_buffer_pointer':'0x2b80','shared_TX_buffer_pointer':'0x2b84',
            'finding':'Both banks use the same global buffer pointers and selected recipe. Enabling both interrupt masks alone does not create two independent streams.',
            'bridge_hypothesis':'A DSP-side bridge could copy local RX401b to BT TX4016 and BT RX401a to local TX4017 while preserving stock PCM pin directions. Not implemented or tested on hardware.'},
        'next':'Verify live DSP memory readback and program ownership. Validate FIFO readiness/ack, frame/slot timing and restoration before any DSP bridge patch.',
        'duplex_Bluetooth_audio_confirmed':False,
        'decoder_limitations':'Explicit ARMS=1; some parallel/extended-register instructions remain misdecoded. No hardware semantics inferred from numeric register addresses alone.'}
    (ROOT/'research/w300-dsp-pcm-driver.json').write_text(json.dumps(report, indent=2)+'\n')
    print('Verified 15 direct PCM register mappings, 22-word packet copy, source/sink bank selection; static analysis only')


if __name__ == '__main__':
    main()
