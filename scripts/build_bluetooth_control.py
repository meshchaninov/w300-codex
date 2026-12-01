"""Build a separate control app; preserve the authorized W300 Bluetooth app."""
import hashlib,json,plistlib,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/bluetooth-control'
def build():
 app=OUT/'W300 Control.app';contents=app/'Contents';binary=contents/'MacOS/w300-control'
 binary.parent.mkdir(parents=True,exist_ok=True)
 info=dict(CFBundleExecutable='w300-control',CFBundleIdentifier='local.codex.w300.control',
   CFBundleName='W300 Control',CFBundleVersion='1',CFBundlePackageType='APPL',LSUIElement=True,
   NSBluetoothAlwaysUsageDescription='Connect to your paired W300i and control its Codex RAM application over Bluetooth.')
 (contents/'Info.plist').write_bytes(plistlib.dumps(info))
 (OUT/'main.swift').write_text((ROOT/'scripts/w300_bluetooth_control.swift').read_text())
 subprocess.run(['clang','-O2','-fobjc-arc','-c',str(ROOT/'scripts/w300_hid_policy.m'),'-o',str(OUT/'hid-policy.o')],check=True)
 subprocess.run(['swiftc','-O','-module-cache-path',str(OUT/'module-cache'),'-import-objc-header',str(ROOT/'scripts/w300_hid_policy.h'),str(OUT/'hid-policy.o'),str(OUT/'main.swift'),str(ROOT/'scripts/w300_sdp_wire.swift'),str(ROOT/'scripts/w300_hfp_gateway.swift'),
   '-framework','IOBluetooth','-framework','CoreBluetooth','-framework','AppKit','-o',str(binary)],check=True)
 subprocess.run(['codesign','--force','--sign','-',str(app)],check=True)
 subprocess.run([str(binary),'--self-test'],check=True)
 report=dict(binary=str(binary),sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),hardware_executed=False,
   original_bluetooth_app_unchanged=True,permission_not_yet_requested=True)
 (OUT/'build.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())
