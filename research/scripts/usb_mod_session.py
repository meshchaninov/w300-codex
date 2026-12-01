raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Interactive staged W300 menu-mod session. Opening it alone never writes flash.

--stage prepare: identify, check personal backup, load signed RAM flash loader.
--stage resume: enter previously installed temporary boot, restore original
               boot area, verify all four blocks, load FS RAM loader.
--stage recover: load signed RAM flash loader and restore original boot area.
Actual initial boot installation is a separate transport.flash('boot') call.
"""
import argparse
import atexit
from se_usb import wait_flash
from usb_cid import identify
from se_gdfs import BackupSession, validate_gdfs
from se_mod import ModTransport, preflight, GDFS

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--wait',type=float,default=600)
parser.add_argument('--stage',choices=['prepare','resume','recover'],required=True)
parser.add_argument('--after-disconnect',action='store_true')
parser.add_argument('--keep-flash',action='store_true',help='After verified boot restoration, keep the flash loader for native patching')
args=parser.parse_args()
preflight()
print('Offline preflight passed. Waiting for USB Flash Device.',flush=True)
link=wait_flash(args.wait,after_disconnect=args.after_disconnect)
atexit.register(link.close)
identity=identify(link)
session=BackupSession(link,identity)
transport=ModTransport(session)
if args.stage=='resume':
    session.report['boot_restore_required']=True
    session.save_manifest()
    transport.enter_patched_boot()
    transport.chain('flash')
    transport.flash('restore')
    transport.verify_restored()
    if args.keep_flash:
        print('P5G flash ready; original boot restored and verified.',flush=True)
    else:
        transport.chain('fs')
        from se_fs import FileSystem
        fs=FileSystem(session)
        fs.start()
        print('FS ready; original boot restored and verified.',flush=True)
else:
    session.production()
    saved=validate_gdfs(GDFS.read_bytes())
    for unit in (6,0xe,0x13,0x18,0xaa):
        if (session.directory/('security-00-%04x.bin'%unit)).read_bytes()!=saved[(0,unit)]:
            raise ValueError('Phone security units differ from saved personal backup')
    cxc=session.read_var(2,0xce9).split(b'\0',1)[0].decode('ascii')
    if cxc.strip()!='R4EA031     prgCXC1123260_GENERIC_JE':
        raise ValueError('Firmware does not match downloaded MAIN: '+repr(cxc))
    session.report['cxc_article']=cxc
    transport.chain('signed_flash')
    if args.stage=='recover': transport.flash('restore')
    print('READY: '+args.stage+'; session '+str(session.directory),flush=True)
