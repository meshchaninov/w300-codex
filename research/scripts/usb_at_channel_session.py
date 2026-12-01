raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Resume existing temporary boot; restore boot first, install reviewed AT probe.

Requires the usual two user-assisted reconnects. No FS/menu operations.
Use -i so the recovery transport remains available if verification fails.
"""
import sys
from se_at_channel import preflight, AtChannelInstaller

preflight()
if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage')+1]!='resume' or '--keep-flash' not in sys.argv:
    raise SystemExit('Only --stage resume --keep-flash is permitted')
from usb_mod_session import transport,session,link

installer=AtChannelInstaller(transport)
installer.backup()
installer.install()
link.close()
session.event('Original boot restored; AT probe verified; USB released. Phone may be powered on.')
print('DONE:',session.directory,flush=True)
