#!/usr/bin/env python3
"""Prepare the Moonlight Android fork with local pairing and Orbit branding."""

import hashlib
import json
import shutil
import subprocess
from prepare_mobile import ROOT, apply_overlay

source = apply_overlay("android")
overlay = ROOT / "clients/android/personal-tools.patch"
apply = ["git", "-C", str(source), "apply"]
if subprocess.run(apply + ["--reverse", "--check", str(overlay)], capture_output=True).returncode:
    subprocess.run(apply + ["--check", str(overlay)], check=True)
    subprocess.run(apply + [str(overlay)], check=True)

personal = source / "app/src/main/java/com/limelight/personal"
personal.mkdir(parents=True, exist_ok=True)
receipt = source / ".orbit-personal-sources.json"
previous = json.loads(receipt.read_text()) if receipt.is_file() else {}
hashes = {}
for java in sorted((ROOT / "clients/android/personal").glob("*.java")):
    dest = personal / java.name
    hashes[java.name] = hashlib.sha256(java.read_bytes()).hexdigest()
    if dest.is_symlink() or (dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest()
                             not in (hashes[java.name], previous.get(java.name))):
        raise SystemExit(f"Preserve your local changes to {dest} before preparing the Android client.")
for name in hashes:
    shutil.copyfile(ROOT / "clients/android/personal" / name, personal / name)
receipt.write_text(json.dumps(hashes, indent=2) + "\n")
resources = source / "app/src/main/res"
for icon in sorted((ROOT / "clients/android/icons").glob("*.png")):
    for name in ("ic_launcher.png", "ic_launcher_foreground.png"):
        shutil.copyfile(icon, resources / f"mipmap-{icon.stem}" / name)

assets = source / "app/src/main/assets/orbit-licenses"
assets.mkdir(parents=True, exist_ok=True)
shutil.copyfile(source / "LICENSE.txt", assets / "GPL-3.0.txt")
shutil.copyfile(ROOT / "clients/android/README.md", assets / "ORBIT-NOTICES.md")
print(f"Prepared the Android client in {source}")
