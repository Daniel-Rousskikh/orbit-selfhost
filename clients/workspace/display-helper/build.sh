#!/bin/sh
set -eu
umask 077
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
output=${1:-"$root/build/Orbit Display.app"}
mkdir -p "$output/Contents/MacOS"
/usr/bin/xcrun clang -fobjc-arc -fblocks -O2 -mmacosx-version-min=14.0 -framework Cocoa -framework ApplicationServices -framework CoreGraphics "$root/main.m" -o "$output/Contents/MacOS/orbit-display"
/usr/bin/python3 - "$output" <<'PY'
import plistlib,sys,pathlib
p=pathlib.Path(sys.argv[1])/'Contents/Info.plist'
p.write_bytes(plistlib.dumps({'CFBundleIdentifier':'io.orbit.display-helper','CFBundleName':'Orbit Display','CFBundleDisplayName':'Orbit Display','CFBundleExecutable':'orbit-display','CFBundlePackageType':'APPL','CFBundleVersion':'1','CFBundleShortVersionString':'0.1.0','LSUIElement':True,'LSMinimumSystemVersion':'14.0','NSHighResolutionCapable':True}))
PY
/usr/bin/codesign --force --sign - --identifier io.orbit.display-helper "$output"
printf '%s\n' "$output/Contents/MacOS/orbit-display"
