"""One explicitly requested download of the native test slot; no retries/PUT."""
from datetime import datetime, timezone
import hashlib,json
from pathlib import Path
from at_channel_probe import sony_ports
from se_obex import Obex
from usb_audio import validate_amr
ROOT=Path(__file__).resolve().parents[1]
port='/dev/cu.usbmodem21304'
if port not in sony_ports():raise SystemExit('Known OBEX port is not on live Sony USB device')
out=ROOT/'backups/audio'/('native-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
out.mkdir(parents=True,mode=0o700)
report={'slot':'/usb/audio/codex-native-probe.amr','download_attempts':1}
try:
    with Obex(port) as phone:
        for folder in ('Память телефона','Звуки'):phone.setpath(folder)
        data=phone.get('codex-native-probe.amr')
    path=out/'codex-native-probe.amr';path.write_bytes(data);path.chmod(0o600)
    report.update(file=str(path),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    try:report.update(validate_amr(data))
    except ValueError as exc:report['validation_error']=str(exc)
except Exception as exc:
    report['transfer_error']=str(exc)
finally:
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
