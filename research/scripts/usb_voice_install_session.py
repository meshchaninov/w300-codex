raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Restore boot then replace v1 with the pinned MMI-mailbox correction. No FS writes."""
import sys
from se_usb_voice import preflight,UsbVoiceInstaller,CODE_SHA
preflight()
if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage')+1]!='resume' or '--keep-flash' not in sys.argv:
    raise SystemExit('Requires --stage resume --keep-flash')
from usb_mod_session import transport,session,link
installer=UsbVoiceInstaller(transport)
installer.backup();installer.install();link.close()
session.report.update(usb_voice_revision=2,usb_voice_sha256=CODE_SHA,usb_released=True,
    filesystem_modified=False,usb_voice_hardware_audio_verified=False)
session.event('USB voice v2 MMI mailbox correction installed and readback verified; original boot restored; USB released')
print('DONE:',session.directory,flush=True)
