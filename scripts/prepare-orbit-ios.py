#!/usr/bin/env python3
"""Prepare the Orbit iPhone/iPad client on macOS."""

import json
import subprocess
from prepare_mobile import ROOT, apply_overlay

source = apply_overlay("ios")
icons = source / "Limelight/Images.xcassets/AppIcon.appiconset"
manifest = icons / "Contents.json"
slots = json.loads(manifest.read_text())
master = ROOT / "clients/ios/assets/orbit-1024.png"
for item in slots["images"]:
    pixels = int(float(item["size"].split("x")[0]) * float(item["scale"][:-1]))
    item["filename"] = f"orbit-{pixels}.png"
    subprocess.run(["sips", "-z", str(pixels), str(pixels), str(master),
                    "--out", str(icons / item["filename"])], stdout=subprocess.DEVNULL, check=True)
manifest.write_text(json.dumps(slots, indent=2) + "\n")

# Keep the feature and its simulator tests readable outside the generated Xcode project.
client = ROOT / "clients/ios"
files = {path: source / "Limelight/ViewControllers" / path.name
         for path in (client / "personal").glob("*.swift")}
files[client / "tests/OrbitFlowTests.swift"] = source / "OrbitFlowTests.swift"
files[client / "tests/OrbitFlow.xcscheme"] = source / "Moonlight.xcodeproj/xcshareddata/xcschemes/OrbitFlow.xcscheme"
for overlay, target in files.items():
    if target.is_symlink() or (target.exists() and target.read_bytes() != overlay.read_bytes()):
        raise SystemExit(f"Preserve your existing {target} before applying this overlay.")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(overlay.read_bytes())
print(f"Prepared the iPhone/iPad client in {source}")
