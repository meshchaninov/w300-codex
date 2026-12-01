#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
app="$project/build/bluetooth/W300 Bluetooth.app"
mkdir -p "$app/Contents/MacOS"
cp "$project/scripts/w300_bluetooth.plist" "$app/Contents/Info.plist"
swiftc -module-cache-path /private/tmp/w300-swift-cache \
  "$project/scripts/w300_bluetooth.swift" \
  -o "$app/Contents/MacOS/w300-bluetooth" \
  -framework IOBluetooth -framework CoreBluetooth -framework CoreAudio
codesign --force --sign - "$app"
