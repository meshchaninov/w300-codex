raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Explicit two-stage local client installation. Original boot restored first."""
import sys
from se_local_client import preflight,LocalInstaller,LocalFiles,pins
preflight()
if '--stage' not in sys.argv:raise SystemExit('Explicit stage required')
stage=sys.argv[sys.argv.index('--stage')+1]
if stage not in ('prepare','resume') or (stage=='resume' and '--keep-flash' not in sys.argv):
    raise SystemExit('Use prepare or resume --keep-flash')
from usb_mod_session import transport,session,link
if stage=='prepare':
    transport.flash('boot');link.close()
    session.report['usb_released']=True
    session.event('Local-client preparation done; battery reconnect required')
else:
    installer=LocalInstaller(transport);installer.backup();installer.install()
    transport.chain('fs');fs=LocalFiles(session);fs.start();fs.install_files()
    transport.send(1,b'\x08');end=link.read_idle(15)
    if end!=b'\x06':raise ValueError('FS finalization not acknowledged')
    link.read_idle(10);link.close()
    session.report.update(local_client_installed=True,local_client_sha256=pins()['code_sha256'],
        usb_released=True,local_client_hardware_verified=False,
        filesystem_modified=bool(session.report.get('local_files_added') or session.report.get('menu_mod_written_and_readback_verified')))
    session.event('Local client + six files + direct Codex menu readback verified; original boot restored; USB released')
print('DONE:',session.directory,flush=True)
