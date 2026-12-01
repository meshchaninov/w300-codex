"""Build recorder/Hello submenu from the exact, phone-tested native v1 menu."""
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'releases/native-hello-v1/build/native/menu.native.ml'
OUT = ROOT / 'build/audio'

def build():
    # Use the immutable release if packaged at its flattened build location.
    source = SOURCE if SOURCE.exists() else ROOT / 'build/native/menu.native.ml'
    original = source.read_bytes()
    assert hashlib.sha256(original).hexdigest() == '5b7884a5ae434b0a241269ea93ab4c2df671ecd1686f2197a809cd4a97219204'
    replacement = '''        <element id="Entertainment">
          <label type="name"><text>Codex</text></label>
          <icon pos="unselected" source="internal">DESKTOP_ENTERTAINMENT_ICN</icon>
          <icon pos="selected" source="internal">DESKTOP_ENTERTAINMENT_SELECTED_ICN</icon>
          <menu id="Menu_Entertainment_Id">
            <label type="title"><text>Codex USB audio</text></label>
            <element id="SoundRecorder">
              <label type="name"><text>Record for Mac</text></label>
              <label type="helptext" textid="MENU_VOICE_MEMO_HLP"/>
              <icon pos="left" source="internal">ENTERTAINMENT_MENU_SOUNDRECORDER_ICN</icon>
              <link type="internal"/>
            </element>
            <element id="CodexNative">
              <label type="name"><text>Hello from Codex</text></label>
              <icon pos="left" source="internal">ENTERTAINMENT_MENU_SOUNDRECORDER_ICN</icon>
              <link type="internal"/>
            </element>
          </menu>
        </element>'''.replace('\n', '\r\n').encode()
    pattern = rb'^        <element id="CodexNative">.*?^        </element>'
    candidate, count = re.subn(pattern, lambda _: replacement, original, flags=re.M | re.S)
    assert count == 1
    before, after = ET.fromstring(original), ET.fromstring(candidate)
    old = before.find('.//element[@id="CodexNative"]')
    new = after.find('.//element[@id="Entertainment"]')
    def shape(e):
        return (e.tag, e.attrib, (e.text or '').strip(), [shape(c) for c in e])
    for tree, element in ((before, old), (after, new)):
        parent = next(p for p in tree.iter() if element in list(p))
        parent.remove(element)
    assert shape(before) == shape(after)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'menu.audio.ml').write_bytes(candidate)
    plan = {'status': 'prepared_not_installed', 'bytes': len(candidate),
            'sha256': hashlib.sha256(candidate).hexdigest(),
            'source_sha256': hashlib.sha256(original).hexdigest(),
            'native_code_changed': False,
            'entries': ['SoundRecorder', 'CodexNative']}
    (OUT / 'menu-plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    print(json.dumps(plan, indent=2))

if __name__ == '__main__':
    build()
