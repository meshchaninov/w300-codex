raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Identify the authorized handset, then prepare temporary boot without an idle REPL gap."""
import sys
from se_ram_loader import preflight
preflight()
if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage')+1]!='prepare':
    raise SystemExit('Only --stage prepare is permitted')
from usb_mod_session import transport,session,link
transport.flash('boot')
link.close()
session.report['usb_released']=True
session.event('RAM loader preparation finished; temporary boot requires battery reconnect and original boot restoration next')
print('PREPARE DONE:',session.directory,flush=True)
