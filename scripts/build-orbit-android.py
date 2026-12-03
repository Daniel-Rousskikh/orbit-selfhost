#!/usr/bin/env python3
"""Build a locally signed debug client or an unsigned release for separate signing."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--sdk", type=Path, default=os.environ.get("ANDROID_HOME"))
parser.add_argument("--java-home", type=Path, default=os.environ.get("JAVA_HOME"))
parser.add_argument("--release", action="store_true", help="Produce an unsigned production build.")
parser.add_argument("--output", type=Path)
args = parser.parse_args()
if not args.sdk or not args.java_home:
    parser.error("Set ANDROID_HOME and JAVA_HOME or pass --sdk and --java-home.")
sdk = args.sdk.resolve()
java = args.java_home.resolve()
for prerequisite in (sdk / "ndk/29.0.14206865", sdk / "build-tools/36.0.0", java / "bin" / ("java.exe" if os.name == "nt" else "java")):
    if not prerequisite.exists():
        sys.exit(f"Missing Android build prerequisite {prerequisite}")
subprocess.run([sys.executable, str(ROOT / "scripts/prepare-orbit-android.py")], check=True)
source = ROOT / "external/moonlight-android"
kind = "release" if args.release else "debug"
env = {**os.environ, "JAVA_HOME": str(java), "ANDROID_HOME": str(sdk)}
wrapper = str(source / ("gradlew.bat" if os.name == "nt" else "gradlew"))
subprocess.run([wrapper, "--no-daemon", "--max-workers=4", f":app:assembleNonRoot{kind.capitalize()}"],
               cwd=source, env=env, check=True)
filename = "app-nonRoot-release-unsigned.apk" if args.release else "app-nonRoot-debug.apk"
artifact = source / f"app/build/outputs/apk/nonRoot/{kind}" / filename
if not args.release:
    signer = "apksigner.bat" if os.name == "nt" else "apksigner"
    subprocess.run([str(sdk / "build-tools/36.0.0" / signer), "verify", str(artifact)], env=env, check=True)
output = args.output or ROOT / ".native-local/releases" / ("Orbit-Android-unsigned.apk" if args.release else "Orbit-Android-debug.apk")
output.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(artifact, output)
print(output)
