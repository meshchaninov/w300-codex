"""Build the menu-bar UI without modifying the authorized Bluetooth helpers."""
import argparse
import json
import plistlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/mac-client'


def build(preview=None):
    global OUT
    if preview: OUT = ROOT / ("build/preview-" + preview)
    app = OUT / 'W300 Codex.app'
    contents = app / 'Contents'
    binary = contents / 'MacOS/W300Codex'
    binary.parent.mkdir(parents=True, exist_ok=True)
    info = dict(CFBundleName='W300 Codex', CFBundleDisplayName='W300 Codex',
                CFBundleIdentifier='io.github.meshchaninov.w300-codex' + ('.preview.' + preview if preview else ''), CFBundleExecutable='W300Codex',
                CFBundleVersion='1', CFBundleShortVersionString='0.1.0', CFBundlePackageType='APPL',
                LSUIElement=True, NSHighResolutionCapable=True, LSMinimumSystemVersion='13.0',
                W300Workspace=str(ROOT),
                NSMicrophoneUsageDescription='Use the W300i microphone for your Codex voice calls.',
                NSBluetoothAlwaysUsageDescription='Connect to your paired Sony Ericsson W300i.',
                NSAppleEventsUsageDescription='Perform actions you request through the Codex agent.')
    if preview: info['W300PreviewMode'] = preview
    (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
    subprocess.run(['swiftc', '-O', '-module-cache-path', str(OUT/'module-cache'),
                    str(ROOT/'native/macos/W300Codex.swift'), '-framework', 'AppKit',
                    '-o', str(binary)], check=True)
    subprocess.run(['codesign', '--force', '--sign', '-', str(app)], check=True)
    subprocess.run([str(binary), '--self-test'], check=True)
    print(json.dumps(dict(app=str(app), bluetooth_helpers_changed=False)))


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--preview',choices=['ready','call','approval']);args=parser.parse_args();build(args.preview)
