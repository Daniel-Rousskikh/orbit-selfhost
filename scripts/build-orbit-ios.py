#!/usr/bin/env python3
"""Build a local iPhone preview. No upload, archive export, or account secrets."""
import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--team", help="Apple development team ID (not a password)")
parser.add_argument("--bundle-id", help="Unique app bundle ID for your development team")
parser.add_argument("--device", help="Connected iPhone identifier; installs and launches after building")
parser.add_argument("--derived-data", type=Path, default=ROOT / ".native-local/ios-build")
args = parser.parse_args()
if args.device and not args.team:
    parser.error("--device requires --team for development signing")
if args.team and not re.fullmatch(r"[A-Z0-9]{10}", args.team):
    parser.error("--team must be a ten-character Apple team identifier")
if args.bundle_id and not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", args.bundle_id):
    parser.error("Provide a reverse-DNS bundle identifier")
subprocess.run([sys.executable, str(ROOT / "scripts/prepare-orbit-ios.py")], check=True)
project = ROOT / "external/moonlight-ios/Moonlight.xcodeproj/project.pbxproj"
settings = json.loads(subprocess.check_output(
    ["plutil", "-convert", "json", "-o", "-", str(project)], text=True))["objects"]
for config in ("FB290D2119B2C406004C83CF", "FB290D2219B2C406004C83CF"):
    values = settings[config]["buildSettings"]
    if values.get("PRODUCT_NAME") != "Orbit" or not values.get("PRODUCT_BUNDLE_IDENTIFIER", "").startswith("io.orbit."):
        raise SystemExit("Prepare the Orbit iOS overlay before building; an io.orbit.* bundle ID is required.")
info = plistlib.loads((ROOT / "external/moonlight-ios/Limelight/Limelight-Info.plist").read_bytes())
if info.get("CFBundleDisplayName") != "Orbit":
    raise SystemExit("The iPhone display name is not Orbit. Run scripts/prepare-orbit-ios.py first.")
developer = Path(os.environ.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer"))
if not (developer / "usr/bin/xcodebuild").exists():
    raise SystemExit("Full Xcode is not installed. Set DEVELOPER_DIR if it is on an external drive.")
env = {**os.environ, "DEVELOPER_DIR": str(developer)}
cmd = [str(developer / "usr/bin/xcodebuild"), "-project",
       str(ROOT / "external/moonlight-ios/Moonlight.xcodeproj"), "-scheme", "Moonlight",
       "-onlyUsePackageVersionsFromResolvedFile", "-configuration", "Debug", "-destination",
       f"id={args.device}" if args.device else "generic/platform=iOS",
       "-derivedDataPath", str(args.derived_data), "-jobs", "4"]
cmd += ([f"DEVELOPMENT_TEAM={args.team}", "-allowProvisioningUpdates"] if args.team
        else ["CODE_SIGNING_ALLOWED=NO"])
if args.bundle_id:
    cmd += [f"PRODUCT_BUNDLE_IDENTIFIER={args.bundle_id}"]
subprocess.run(cmd + ["build"], env=env, check=True)
app = args.derived_data / "Build/Products/Debug-iphoneos/Orbit.app"
if not app.is_dir():raise SystemExit("Build did not produce Orbit.app")
product=plistlib.loads((app / "Info.plist").read_bytes())
if product.get("CFBundleDisplayName")!="Orbit" or product.get("CFBundleIdentifier") != (args.bundle_id or "io.orbit.selfhost.ios"):
    raise SystemExit("Built product has unexpected branding or bundle identity")
executable=app/product["CFBundleExecutable"]
architectures=subprocess.check_output(["xcrun","lipo","-archs",str(executable)],env=env,text=True).split()
if "arm64" not in architectures:raise SystemExit("Device build lacks arm64 code")
if args.team:subprocess.run(["codesign","--verify","--deep","--strict",str(app)],check=True)
print("Verified Orbit device build identity and arm64 architecture. Physical streaming is not yet verified.")
if args.device:
    subprocess.run(["xcrun", "devicectl", "device", "install", "app", "--device", args.device,
                    str(app)], env=env, check=True)
    bundle_id = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    subprocess.run(["xcrun", "devicectl", "device", "process", "launch", "--device", args.device,
                    bundle_id], env=env, check=True)
