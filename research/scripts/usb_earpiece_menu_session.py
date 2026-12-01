raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Resume, restore boot, then install the exact prepared earpiece menu.

Run with -i to retain the session for inspection if a check fails.
The native code was already installed and verified in the prior session.
"""
import hashlib
from pathlib import Path
import sys

if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage') + 1] != 'resume' or '--keep-flash' in sys.argv:
    raise SystemExit('Only --stage resume with FS loader is permitted')

from usb_mod_session import transport, session, fs, link
from se_fs import MENU

original = fs.read(MENU)
if hashlib.sha256(original).hexdigest() != '973e899596ceab7169668cf08b64395a1373de27c04b97310605d15c0909117c':
    raise ValueError('Live menu differs from verified recorder submenu')
session.save('menu.original.ml', original)
if fs.read(MENU) != original:raise ValueError('Two menu reads differ')
candidate = (Path(__file__).resolve().parents[1] / 'build/audio/menu.earpiece.ml').read_bytes()
if hashlib.sha256(candidate).hexdigest() != '0188f9b7f0956550966acd6f05c34135ee1672f32cd15c3f707e17fa38f55f10':
    raise ValueError('Unreviewed earpiece menu')
fs.replace_menu(candidate, original)
stat = fs.stat(MENU)
if stat['mode'] & 0o777 != 0o666 or stat['size'] != len(candidate):
    raise ValueError('Menu attributes mismatch')
session.report['earpiece_menu_stat'] = stat
transport.send(1, b'\x08')
end = link.read_idle(15)
if end != b'\x06':raise ValueError('FS end acknowledgement missing: ' + end.hex())
settle = link.read_idle(10)
link.close()
session.report['earpiece_menu_installed'] = True
session.report['earpiece_fs_end_ack'] = end.hex()
session.report['earpiece_fs_settle'] = settle.hex()
session.event('Earpiece menu installed and readback verified; FS finalized, USB released')
print('DONE:', session.directory, stat, flush=True)
