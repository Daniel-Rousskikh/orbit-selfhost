#!/usr/bin/env python3
"""Install Moonlight's checksum-pinned macOS or Windows build libraries."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

BASE_URL = "https://github.com/moonlight-stream/moonlight-qt-deps/releases/download/v22/"
ASSETS = {
    "mac": ("macOS-universal.zip", "18c017f0c8f6113c9ee75319355cf9ff5142d6344cd1b640193600096d916771"),
    "windows-x64": ("Windows-x64.zip", "7b45f00109d90c24afd68d63568924f25a735627b542f6dd21657da7c7024fa2"),
    "windows-arm64": ("Windows-ARM64.zip", "e90d061af95bfbbe099f26e9e1ddc638e72cc1add708ea5a371fe6e6bc40b4d9"),
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("platform", choices=ASSETS)
parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "external" / "moonlight-qt")
args = parser.parse_args()
if not (args.source / "moonlight-qt.pro").is_file():
    parser.error("Fetch the Moonlight Qt checkout first.")
platform_dir = "mac" if args.platform == "mac" else "windows"
dest = args.source / "libs" / platform_dir
if dest.exists():
    raise SystemExit(f"{dest} already exists. Keep it, or move it aside before reinstalling.")
dest.parent.mkdir(parents=True, exist_ok=True)
filename, expected = ASSETS[args.platform]
with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
    stage = Path(temp) / "contents"
    archive = Path(temp) / filename
    digest = hashlib.sha256()
    with urlopen(BASE_URL + filename, timeout=45) as response, archive.open("xb") as out:
        if not response.geturl().startswith("https://"):
            raise SystemExit("HTTPS is required for this dependency.")
        for chunk in iter(lambda: response.read(1024 * 1024), b""):
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != expected:
        raise SystemExit(f"SHA-256 mismatch for {filename}.")
    stage.mkdir()
    with ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            name = PurePosixPath(entry.filename)
            if (name.is_absolute() or ".." in name.parts or "\\" in entry.filename
                    or ":" in entry.filename or stat.S_ISLNK(entry.external_attr >> 16)):
                raise SystemExit(f"Unexpected dependency path in {filename}.")
            target = stage.joinpath(*name.parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out)
    stage.rename(dest)
print(f"Verified and installed {filename} in {dest}.")
