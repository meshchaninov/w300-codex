raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Staged v4 worker installation; exact v3 baseline and original boot restore."""
import sys
from se_bt_owner_loader import preflight,BtOwnerInstaller,CODE_SHA
preflight()
if '--stage' not in sys.argv:raise SystemExit('Explicit stage required')
stage=sys.argv[sys.argv.index('--stage')+1]
if stage not in ('prepare','resume') or (stage=='resume' and '--keep-flash' not in sys.argv):
    raise SystemExit('Use prepare or resume --keep-flash')
from usb_mod_session import transport,session,link
if stage=='prepare':
    transport.flash('boot');link.close()
    session.report['usb_released']=True
    session.event('v4 worker preparation finished; battery reconnect required to restore original boot and install')
else:
    installer=BtOwnerInstaller(transport);installer.backup();installer.install();link.close()
    session.report.update(ram_loader_revision=4,ram_loader_sha256=CODE_SHA,usb_released=True,
                         filesystem_modified=False,ram_loader_hardware_verified=False)
    session.event('Resident worker v4 readback verified; original boot restored; USB released')
print('DONE:',session.directory,flush=True)
