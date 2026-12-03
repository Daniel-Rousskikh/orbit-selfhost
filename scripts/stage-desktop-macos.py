#!/usr/bin/env python3
"""Stage and ad-hoc sign a local development app from a completed macOS build."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("built_app", type=Path)
parser.add_argument("destination", type=Path)
parser.add_argument("--macdeployqt", default="macdeployqt")
parser.add_argument("--source", type=Path, default=root / "external" / "moonlight-qt")
args = parser.parse_args()
dest = args.destination.resolve()
if dest.name != "Orbit.app" or dest.exists():
    parser.error("Choose an unused destination ending in Orbit.app.")
if not (args.built_app / "Contents" / "MacOS" / "Orbit").is_file():
    parser.error("Build the Orbit desktop client first.")
dest.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=dest.parent) as temporary:
    app = Path(temporary) / "Orbit.app"
    subprocess.run(["ditto", args.built_app, app], check=True)
    result = subprocess.run([
        args.macdeployqt, str(app), "-qmldir=" + str(args.source.resolve() / "app" / "gui"),
        "-no-codesign", "-appstore-compliant",
    ], check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # Qt deploys optional database drivers even for non-SQL applications.
    # None are used by Orbit. A Qt kit may reference missing local vendor SDKs.
    sql = app / "Contents" / "PlugIns" / "sqldrivers"
    if sql.exists():
        shutil.rmtree(sql)
    unexpected = [line for line in result.stdout.splitlines()
                  if line.startswith("ERROR:") and "libmimerapi.dylib" not in line
                  and "libiodbc.2.dylib" not in line and "libpq.5.dylib" not in line]
    if unexpected:
        raise SystemExit("\n".join(unexpected))
    notices = app / "Contents" / "Resources" / "Licenses"
    notices.mkdir(exist_ok=True)
    for asset in ("COPYING", "README.md", "upstream.lock.json"):
        shutil.copyfile(root / "clients" / "moonlight" / asset, notices / asset)
    shutil.copyfile(root / "THIRD_PARTY_NOTICES.md", notices / "THIRD_PARTY_NOTICES.md")
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", app], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    app.rename(dest)
print(dest)
