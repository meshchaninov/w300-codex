raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Open an interactive session and back up system menu; no automatic writes."""
import atexit
from se_usb import wait_flash
from usb_cid import identify
from se_gdfs import BackupSession
from se_fs import FileSystem,MENU

link=wait_flash(600)
atexit.register(link.close)
identity=identify(link)
session=BackupSession(link,identity)
session.production()
session.cs_loader()
fs=FileSystem(session)
fs.start()
original_menu=fs.read(MENU)
session.save('menu.original.ml',original_menu)
assert fs.read(MENU)==original_menu
print('Original menu backed up twice:',len(original_menu),'bytes;',session.directory,flush=True)
