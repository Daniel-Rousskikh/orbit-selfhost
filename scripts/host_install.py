"""Install a pinned upstream Sunshine package as the current user."""
# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / 'packaging/host/upstream.json').read_text())
RELEASE = 'https://github.com/SunshineStream/Sunshine/releases/download/'


def artifact():
    arch = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64'}.get(
        platform.machine().lower(), platform.machine().lower())
    key = f'{sys.platform}-{arch}'
    if key not in MANIFEST['artifacts']:
        raise ValueError(f'No pinned Sunshine package for {key}. See the upstream installation guide.')
    return MANIFEST['artifacts'][key]


def verify_file(path, entry):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry['bytes']:
        raise ValueError('Unexpected Sunshine file or size.')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != entry['sha256']:
        raise ValueError('Sunshine package does not match the pinned SHA-256.')


def download(path, entry):
    url = f"{RELEASE}{MANIFEST['version']}/{entry['file']}"
    with urllib.request.urlopen(url, timeout=60) as response, path.open('xb') as out:
        if not response.geturl().startswith('https://'):
            raise ValueError('Expected an HTTPS release download.')
        remaining = entry['bytes']
        while remaining:
            data = response.read(min(1024 * 1024, remaining))
            if not data:
                break
            out.write(data)
            remaining -= len(data)
        if remaining or response.read(1):
            raise ValueError('Incomplete or oversized Sunshine download.')
    verify_file(path, entry)


def verify_mac(app):
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', app], check=True)
    details = subprocess.run(['/usr/bin/codesign', '-dv', '--verbose=4', app],
                             check=True, capture_output=True, text=True).stderr.splitlines()
    if 'TeamIdentifier=F8XQ7XCN2R' not in details:
        raise ValueError('Unexpected Sunshine signing team.')
    import plistlib
    with (app / 'Contents/Info.plist').open('rb') as info:
        metadata = plistlib.load(info)
    if metadata.get('CFBundleIdentifier') != 'dev.lizardbyte.app.Sunshine' or metadata.get(
            'CFBundleShortVersionString') != MANIFEST['version'].lstrip('v'):
        raise ValueError('Unexpected Sunshine application identity or version.')
    subprocess.run(['/usr/sbin/spctl', '--assess', '--type', 'execute', app], check=True)


def install(directory):
    entry = artifact()
    directory = directory.expanduser().absolute()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or (os.name == 'posix' and (
            directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o022)):
        raise ValueError('Choose a directory you own that other users cannot modify.')
    name = 'Sunshine.app' if sys.platform == 'darwin' else entry['file']
    final = directory / name
    if final.is_symlink():
        raise ValueError('Choose a destination without a symbolic link at the package path.')
    if final.exists():
        if sys.platform == 'darwin':
            verify_mac(final)
        else:
            verify_file(final, entry)
        return final
    with tempfile.TemporaryDirectory(prefix='.orbit-download-', dir=directory) as temp:
        stage = Path(temp)
        package = stage / entry['file']
        download(package, entry)
        if sys.platform == 'darwin':
            mount = stage / 'mount'
            mount.mkdir()
            subprocess.run(['/usr/bin/hdiutil', 'attach', '-readonly', '-noautoopen', '-nobrowse',
                            '-mountpoint', mount, package], check=True, stdout=subprocess.DEVNULL)
            try:
                candidate = stage / name
                subprocess.run(['/usr/bin/ditto', mount / name, candidate], check=True)
                verify_mac(candidate)
            finally:
                subprocess.run(['/usr/bin/hdiutil', 'detach', mount], check=True, stdout=subprocess.DEVNULL)
            # macOS refuses to rename a directory over an existing non-empty bundle.
            candidate.rename(final)
        else:
            if sys.platform.startswith('linux'):
                package.chmod(0o700)
            # Link publishes only a complete file and fails if the destination has appeared.
            os.link(package, final)
    return final
