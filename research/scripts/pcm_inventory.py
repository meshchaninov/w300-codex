"""Build/test a fixed read-only PCM cache snapshot; --port runs one live read."""
import argparse
import json
import struct
from datetime import datetime, timezone
from build_ram_loader import ROOT, FLAGS, run, package, symbols, sha

OUT = ROOT / 'build/pcm-inventory'
SOURCE = 'native/ram/pcm_inventory.c'


def build_test():
    from test_bt_native import NativeMachine, DATA, P
    from unicorn import UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC, UC_ARM_REG_LR
    OUT.mkdir(exist_ok=True)
    obj, elf = OUT / 'inventory.o', OUT / 'inventory.elf'
    run('arm-none-eabi-gcc', *FLAGS, '-c', str(ROOT / SOURCE), '-o', str(obj))
    run('arm-none-eabi-ld', '--emit-relocs', '-T', str(ROOT / 'native/ram/module.ld'), '-o', str(elf), str(obj))
    blob, meta = package(elf, 119, 120)
    (OUT / 'inventory.ram').write_bytes(blob)
    class Machine(NativeMachine):
        def hook(self, u, address, size, data):
            if address == 0x120000:
                u.reg_write(UC_ARM_REG_R0, 0)
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return
            return super().hook(u, address, size, data)
    m = Machine(blob, symbols(elf)); u = m.u
    u.mem_map(0x4c048000, 0x4000); u.mem_map(0x120000, 4096)
    cache, dsp, bt = bytes(range(60)), bytes(range(44)), b'\x02\x01\x03\x04\x05'
    u.mem_write(0x4c048a91, cache); u.mem_write(0x4c04a670, dsp); u.mem_write(0x4c04b2ed, bt)
    for address, value in ((0x4c0495c2, 2), (0x4c0495db, 1), (0x4c04a73e, 3)):
        u.mem_write(address, bytes([value]))
    def no_global_writes(u, access, address, size, value, data):
        assert not 0x4c000000 <= address < 0x4d000000, hex(address)
    u.hook_add(UC_HOOK_MEM_WRITE, no_global_writes)
    api, state, message = DATA + 128, DATA + 256, DATA + 1024
    u.mem_write(api, struct.pack('<5I', 3, 0, 0x120001, 0, 1))
    assert m.call('module_entry', api, state, 1, 0) == 0
    expected = struct.pack('<II', 0x314d4350, 119) + cache[:51] + bytes(9) + dsp + bt + bytes([2, 1, 3])
    # Requests return the captured snapshot, even if globals later change.
    u.mem_write(0x4c048a91, bytes(60))
    u.mem_write(message, P(1) + bytes(200))
    assert m.call('module_entry', api, state, 4, message) == 0
    assert m.word(message + 68) == 120
    assert bytes(u.mem_read(message + 72, 120)) == expected
    u.mem_write(message, P(2))
    assert m.call('module_entry', api, state, 4, message) == -1
    u.mem_write(message, P(1) + b'\1')
    assert m.call('module_entry', api, state, 4, message) == -1
    assert m.call('module_entry', api, state, 3, 0) == 0
    assert not m.sent
    report = dict(passed=True, sha256=sha(blob), source_sha256=sha((ROOT / SOURCE).read_bytes()),
                  hardware_access=False, firmware_global_writes=False,
                  checks=['fixed snapshot', 'frozen snapshot', 'bad length', 'bad operation', 'stop', 'no global writes', 'no OSE sends'], **meta)
    (OUT / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PCM snapshot ARM checks passed; no firmware-global writes or native requests')


def live(port):
    from ram_loader_host import RamPhone, RamSerial, validate_package
    from bt_capsule_host import VOICE_SHA
    blob = (OUT / 'inventory.ram').read_bytes()
    verification = json.loads((OUT / 'verification.json').read_text())
    assert verification['passed'] and verification['sha256'] == sha(blob)
    assert verification['source_sha256'] == sha((ROOT / SOURCE).read_bytes())
    validate_package(blob)
    voice = (ROOT / 'build/ram-loader/voice.ram').read_bytes(); assert sha(voice) == VOICE_SHA
    path = ROOT / 'reports' / ('pcm-inventory-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    report = dict(status='started', flash_writes=False, audio_started=False, hardware_register_writes=False,
                  module_sha256=sha(blob), snapshot_is_hardware_readback=False)
    serial = None; phone = None; sid = None; installed = False
    try:
        serial = RamSerial(port); phone = RamPhone(serial); phone.identify()
        state = phone.state(); report['initial_state'] = state
        if not state or not state['open'] or state['mode'] not in (0, 1):
            raise RuntimeError('Idle open RAM screen required')
        sid = state['sid']; phone.upload(sid, blob); installed = True
        assert phone.request(5, sid) == 119
        state = phone.state()
        assert state['sid'] == sid and state['open'] and state['tag'] == 119 and state['mode'] == 2
        count = phone.request(8, sid, 1, *([0] * 32))
        response = phone.command(9, sid, phone.last_sequence)
        assert response.startswith('+ERAM:D,')
        raw = bytes.fromhex(response.split(',')[1]); assert len(raw) == count == 120
        assert raw[:8] == struct.pack('<II', 0x314d4350, 119)
        report['cache'] = [dict(api_register=hex(0xc0+i), address_byte=raw[8+3*i],
                               value=raw[9+3*i], metadata=raw[10+3*i]) for i in range(17)]
        report.update(DSP_configuration_hex=raw[68:112].hex(), BT_PCM_configuration_hex=raw[112:117].hex(),
                      AUC_open_paths=raw[117], BT_route_enabled=raw[118], audio_manager_flag=raw[119])
        report['status'] = 'completed'
    except BaseException as exc:
        report.update(status='failed', error=str(exc)); raise
    finally:
        if installed and phone:
            try:
                state = phone.state()
                if state and state['sid'] == sid and state['open'] and state['tag'] == 119:
                    phone.upload(sid, voice)
                    report['voice_restored_without_start'] = True
                    report['final_state'] = phone.state()
                else:
                    report['restore_skipped'] = 'Screen/session/module changed'
            except Exception as exc:
                report['cleanup_error'] = str(exc)
        if serial: serial.close()
        report['USB_released'] = True
        path.write_text(json.dumps(report, indent=2) + '\n'); print(path, flush=True)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--port')
    args = parser.parse_args()
    if args.port: live(args.port)
    else: build_test()
