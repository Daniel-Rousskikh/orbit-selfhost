#!/usr/bin/env python3
"""Apply the self-hosted desktop changes to the pinned Moonlight Qt revision."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
component = root / "clients" / "moonlight"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=root / "external" / "moonlight-qt")
source = parser.parse_args().source.resolve()


def git(*args, check=True, quiet=False):
    return subprocess.run(
        ["git", "-C", str(source), *args], check=check, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None,
    )


commit = json.loads((component / "upstream.lock.json").read_text())["commit"]
if git("rev-parse", "HEAD").stdout.strip() != commit:
    raise SystemExit("The checkout must be at the revision pinned in clients/moonlight/upstream.lock.json.")
patch = str(component / "desktop.patch")
icons = [component / "orbit.icns", component / "orbit.ico"]
for icon in icons:
    target = source / "app" / icon.name
    if target.is_symlink() or (target.exists() and target.read_bytes() != icon.read_bytes()):
        raise SystemExit(f"Preserve your existing {target} before applying the overlay.")

if git("apply", "--reverse", "--check", patch, check=False, quiet=True).returncode:
    git("apply", "--check", patch)
    git("apply", patch)

for icon in icons:
    target = source / "app" / icon.name
    if not target.exists():
        shutil.copyfile(icon, target)
print("Orbit desktop overlay is ready.")
