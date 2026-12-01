"""Offline build of the separate, fixed-file earpiece probe for W300 R4EA031."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import xml.etree.ElementTree as ET
from se_mod import preflight

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/audio'
BASE = 0x4567c100
TABLE = 0x4457216c
MENU_SHA = '973e899596ceab7169668cf08b64395a1373de27c04b97310605d15c0909117c'

def build():
    preflight()
    obj, elf, binary = [OUT / n for n in ('earpiece.o', 'EarpieceProbe.elf', 'EarpieceProbe.bin')]
    subprocess.run(['arm-none-eabi-as', '-o', str(obj), str(ROOT / 'native/earpiece_probe.S')], check=True)
    subprocess.run(['arm-none-eabi-ld', '--build-id=none', '-Ttext', hex(BASE), '-e', 'ear_entry', '-o', str(elf), str(obj)], check=True)
    subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '--only-section=.text', str(elf), str(binary)], check=True)
    symbols = subprocess.check_output(['arm-none-eabi-nm', str(elf)], text=True)
    names = {n: int(a, 16) for a, t, n in (line.split() for line in symbols.splitlines())}
    code = binary.read_bytes()
    assert names['ear_entry'] == BASE and len(code) < 1024
    # Check Thumb bit in the static observer's callback/AddRef/Release slots.
    for offset in (8, 12, 60):
        assert struct.unpack_from('<I', code, names['observer_vtable'] - BASE + offset)[0] == names['noop'] | 1
    current = (OUT / 'menu.audio.ml').read_bytes()
    assert hashlib.sha256(current).hexdigest() == MENU_SHA
    assert b'CodexEar' not in current and b'Menu_Hook_5_Id' not in current
    item = '''            <element id="CodexEar">
              <label type="name"><text>Hear Mac reply</text></label>
              <icon pos="left" source="internal">ENTERTAINMENT_MENU_SOUNDRECORDER_ICN</icon>
              <link type="internal"/>
            </element>
'''.replace('\n', '\r\n').encode()
    needle = b'            <element id="CodexNative">'
    assert current.count(needle) == 1
    menu = current.replace(needle, item + needle)
    before, after = ET.fromstring(current), ET.fromstring(menu)
    entry = after.find('.//element[@id="CodexEar"]')
    next(p for p in after.iter() if entry in list(p)).remove(entry)
    def shape(e):return (e.tag, e.attrib, (e.text or '').strip(), [shape(c) for c in e])
    assert shape(before) == shape(after)
    (OUT / 'menu.earpiece.ml').write_bytes(menu)
    plan = {'status': 'prepared_not_installed', 'base': BASE, 'entry': BASE | 1,
            'table': TABLE, 'table_old': '06fd664455d00d45',
            'table_new': struct.pack('<II', names['ear_menu_id'], BASE | 1).hex(),
            'code_bytes': len(code), 'code_sha256': hashlib.sha256(code).hexdigest(),
            'menu_sha256': hashlib.sha256(menu).hexdigest(), 'old_menu_sha256': MENU_SHA,
            'symbols': names, 'file': '/usb/audio/codex-reply-01.mp3',
            'real_phone_earpiece_verified': False}
    (OUT / 'earpiece-plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    print(json.dumps(plan, indent=2))

if __name__ == '__main__':build()
