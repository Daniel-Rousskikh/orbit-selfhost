#!/usr/bin/env python3
"""Prepare the Moonlight Android fork with local pairing and Orbit branding."""

import shutil
from prepare_mobile import ROOT, apply_overlay

source = apply_overlay("android")
resources = source / "app/src/main/res"
for icon in sorted((ROOT / "clients/android/icons").glob("*.png")):
    for name in ("ic_launcher.png", "ic_launcher_foreground.png"):
        shutil.copyfile(icon, resources / f"mipmap-{icon.stem}" / name)

assets = source / "app/src/main/assets/orbit-licenses"
assets.mkdir(parents=True, exist_ok=True)
shutil.copyfile(source / "LICENSE.txt", assets / "GPL-3.0.txt")
shutil.copyfile(ROOT / "clients/android/README.md", assets / "ORBIT-NOTICES.md")
print(f"Prepared the Android client in {source}")
