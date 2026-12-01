"""Read-only local readiness report; no Bluetooth, microphone or network access."""
import hashlib,importlib.util,json,platform,shutil,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 checks=[]
 def check(name,ok,detail):checks.append(dict(check=name,ok=bool(ok),detail=detail))
 check('macOS',platform.system()=='Darwin',platform.system())
 check('Codex CLI',shutil.which('codex'),'Install and sign in to Codex CLI separately; account voice access is not checked here.')
 py=ROOT/'build/voice/venv/bin/python'
 ready=py.exists() and subprocess.run([str(py),'-c','import aiortc, av, numpy'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
 check('Python audio dependencies',ready,'Run scripts/setup_macos.py')
 for path in ('build/mac-client/W300 Codex.app/Contents/MacOS/W300Codex','build/bluetooth-control/W300 Control.app/Contents/MacOS/w300-control','build/bluetooth/W300 Bluetooth.app/Contents/MacOS/w300-bluetooth','build/bluetooth/w300-audio-stream'):
  check(path,(ROOT/path).is_file(),'Local build output')
 target=ROOT/'build/bluetooth/target.json'
 try:
  import re
  selected=json.loads(target.read_text());ok=bool(re.fullmatch(r'(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}',selected.get('address','')))
 except (OSError,ValueError,TypeError):ok=False
 check('Bluetooth target configured',ok,'Pair in macOS, then run scripts/configure_phone.py; actual pairing is not checked.')
 try:
  from conversation_ram_host import Bundle
  from import_phone_bundle import KNOWN
  b=Bundle.load();ok=hashlib.sha256(b''.join(x.blob for x in (*b.providers,b.screen))).hexdigest()==KNOWN
 except (OSError,ValueError,KeyError):ok=False
 check('Verified phone bundle',ok,'Requires your own local artifacts; see docs/PHONE.md')
 print(json.dumps(dict(ready=all(x['ok'] for x in checks),checks=checks),indent=2,ensure_ascii=False))
 return 0 if all(x['ok'] for x in checks) else 1
if __name__=='__main__':sys.exit(main())
