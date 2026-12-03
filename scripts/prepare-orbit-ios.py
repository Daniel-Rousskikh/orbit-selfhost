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
print(f"Prepared the iPhone/iPad client in {source}")
