raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Restore original boot, install verified RAM host, preserve filesystem/menu."""
import sys
from se_ram_loader import preflight,RamLoaderInstaller,CODE_SHA
preflight()
if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage')+1]!='resume' or '--keep-flash' not in sys.argv:
    raise SystemExit('Requires --stage resume --keep-flash')
from usb_mod_session import transport,session,link
installer=RamLoaderInstaller(transport)
installer.backup();installer.install();link.close()
session.report.update(ram_loader_revision=3,ram_loader_sha256=CODE_SHA,usb_released=True,
    filesystem_modified=False,ram_loader_hardware_verified=False)
session.event('RAM loader installed and readback verified; original boot restored; USB released')
print('DONE:',session.directory,flush=True)
