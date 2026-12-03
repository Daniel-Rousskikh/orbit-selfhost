"""Install a pinned upstream Sunshine package as the current user."""
# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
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
        if os.name == 'posix' and os.fstat(stream.fileno()).st_mode & 0o022:
            raise ValueError('Choose a Sunshine package that other users cannot modify.')
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != entry['sha256']:
        raise ValueError('Sunshine package does not match the pinned SHA-256.')


def download(path, entry):
    url = f"{RELEASE}{MANIFEST['version']}/{entry['file']}"
    with urllib.request.urlopen(url, timeout=60) as response, open(
            path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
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


def verify_installed(path, entry):
    if path.is_symlink():
        raise ValueError('Choose a destination without a symbolic link at the package path.')
    if sys.platform == 'darwin':
        verify_mac(path)
    else:
        verify_file(path, entry)
        if sys.platform.startswith('linux') and not os.access(path, os.X_OK):
            info = path.stat()
            if info.st_uid != os.getuid() or info.st_nlink != 1:
                raise ValueError('Choose your own copy of the verified AppImage to enable execution.')
            path.chmod((stat.S_IMODE(info.st_mode) & 0o755) | stat.S_IXUSR)
            if not os.access(path, os.X_OK):
                raise ValueError('Choose a destination that permits executing the verified AppImage.')
    return path


def publish_mac_app(candidate, destination):
    # renamex_np(RENAME_EXCL) can publish a complete directory without replacing
    # even an empty directory that appeared while the package was downloading.
    import ctypes
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(candidate), os.fsencode(destination), 0x00000004):
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number), destination)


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
        return verify_installed(final, entry)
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
            try:
                publish_mac_app(candidate, final)
            except FileExistsError:
                return verify_installed(final, entry)
        else:
            if sys.platform.startswith('linux'):
                package.chmod(0o700)
            # Link publishes only a complete file and fails if the destination has appeared.
            try:
                os.link(package, final)
            except FileExistsError:
                return verify_installed(final, entry)
    return final
