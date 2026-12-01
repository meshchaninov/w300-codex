raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Restore original boot and replace v4 with v5 lifecycle correction; no filesystem writes."""
import sys
from se_conversation_probe import preflight,ConversationProbeInstaller,CODE_SHA
preflight()
if '--stage' not in sys.argv or sys.argv[sys.argv.index('--stage')+1]!='resume' or '--keep-flash' not in sys.argv:
    raise SystemExit('Requires --stage resume --keep-flash')
from usb_mod_session import transport,session,link
installer=ConversationProbeInstaller(transport)
installer.backup();installer.install()
link.close()
session.report.update(conversation_probe_revision=5,conversation_probe_sha256=CODE_SHA,
    conversation_probe_code_installed=True,filesystem_modified=False,usb_released=True)
session.event('Conversation probe v5 lifecycle correction verified; original boot restored; USB released')
print('DONE:',session.directory,flush=True)
