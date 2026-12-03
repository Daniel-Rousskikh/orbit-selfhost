"""Private, atomically updated local grants and the host's TLS identity."""
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import subprocess
import tempfile

PORT = 48443
SCOPES = {'files', 'clipboard'}
TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{43}\Z')
ID_RE = re.compile(r'[0-9a-f]{32}\Z')


def label(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 96 or not text.isprintable():
        raise ValueError('Choose a printable name of 1 to 96 characters.')
    return text.strip()


def authority(host, port):
    if not 1 <= port <= 65535:
        raise ValueError('Choose a valid TCP port.')
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        parts = host.split('.')
        if len(host) > 253 or not all(re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', part) for part in parts):
            raise ValueError('Choose a LAN/VPN address or DNS name without a port or path.')
        return f'{host}:{port}'
    if '%' in host or addr.is_unspecified or addr.is_multicast:
        raise ValueError('Choose a reachable LAN/VPN address.')
    return f'[{addr}]:{port}' if addr.version == 6 else f'{addr}:{port}'


def public_fingerprint(path):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(path.read_text('ascii'))).hexdigest()


class Store:
    def __init__(self, path):
        if os.name != 'posix':
            raise ValueError('Hosting Personal requires macOS or Linux.')
        self.path = Path(path).expanduser().absolute()
        self.config = self.path / 'devices.json'
        self.cert = self.path / 'cert.pem'
        self.key = self.path / 'key.pem'

    def ensure_dir(self, create=False):
        if create:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('The Personal profile must be a directory you own with mode 0700.')

    def assert_private_file(self, path):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError('Personal profile files must be private, regular files you own.')

    @contextlib.contextmanager
    def locked(self):
        import fcntl
        fd = os.open(self.path / 'state.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+b') as handle:
            self.assert_private_file(self.path / 'state.lock')
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def load(self):
        self.ensure_dir()
        self.assert_private_file(self.config)
        return json.loads(self.config.read_text('utf8'))

    def save(self, data):
        with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=self.path, delete=False) as f:
            try:
                json.dump(data, f, ensure_ascii=False)
                f.write('\n')
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, self.config)
            finally:
                Path(f.name).unlink(missing_ok=True)

    def initialize(self, name):
        name = label(name)
        self.ensure_dir(create=True)
        with self.locked():
            if self.config.exists():
                self.load()
                self.assert_private_file(self.key)
                self.assert_private_file(self.cert)
                return
            if set(p.name for p in self.path.iterdir()) - {'state.lock'}:
                raise ValueError('Choose an empty private directory for a new Personal profile.')
            # Write all secrets inside a private staging directory before publishing them.
            with tempfile.TemporaryDirectory(dir=self.path) as tmp:
                key = Path(tmp) / 'key.pem'
                cert = Path(tmp) / 'cert.pem'
                subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:3072', '-sha256',
                                '-nodes', '-days', '730', '-subj', '/CN=Orbit Personal', '-keyout',
                                str(key), '-out', str(cert)], check=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=60)
                key.chmod(0o600)
                cert.chmod(0o600)
                try:
                    os.replace(key, self.key)
                    os.replace(cert, self.cert)
                    with (self.path / '.gitignore').open('x') as ignore:
                        ignore.write('*\n')
                    self.save({'name': name, 'roots': {}, 'devices': {}})
                except BaseException:
                    if not self.config.exists():
                        for path in (self.key, self.cert, self.path / '.gitignore'):
                            path.unlink(missing_ok=True)
                    raise

    def update(self, op):
        self.ensure_dir()
        with self.locked():
            data = self.load()
            result = op(data)
            self.save(data)
            return result

    def folder(self, name, path):
        name = label(name)
        path = Path(path).expanduser().resolve(strict=True)
        home = Path.home().resolve()
        profile = self.path.resolve()
        if (not path.is_dir() or path == home or path in home.parents or path == profile or
                path in profile.parents or profile in path.parents or any(p.startswith('.') for p in path.parts)):
            raise ValueError('Choose a dedicated visible folder outside the Personal profile, not your home or its ancestors.')
        s = path.stat()
        def register(data):
            if len(data['roots']) >= 64:
                raise ValueError('This host already has 64 folders.')
            if any(r['name'] == name or r['path'] == str(path) for r in data['roots'].values()):
                raise ValueError('That folder or name is already registered.')
            key = secrets.token_hex(16)
            data['roots'][key] = {'name': name, 'path': str(path), 'dev': s.st_dev, 'ino': s.st_ino}
            return key
        return self.update(register)

    def pair(self, name, host, port, grants, roots=None):
        name, hostport = label(name), authority(host, port)
        grants = set(grants)
        if not grants or not grants <= SCOPES or (roots and 'files' not in grants):
            raise ValueError('Choose at least one supported grant. Only a files grant can include roots.')
        token = secrets.token_urlsafe(32)
        device = secrets.token_hex(16)
        fingerprint = public_fingerprint(self.cert)
        def add(data):
            if len(data['devices']) >= 128:
                raise ValueError('Revoke an unused device before pairing another.')
            permitted = set(data['roots'] if roots is None else roots) if 'files' in grants else set()
            if 'files' in grants and (not permitted or not permitted <= data['roots'].keys()):
                raise ValueError('Register at least one folder and select valid root IDs.')
            data['devices'][device] = {'name': name, 'grants': sorted(grants), 'roots': sorted(permitted),
                                       'token_hash': hashlib.sha256(token.encode('ascii')).hexdigest()}
        self.update(add)
        return f'orbit-personal://{hostport}/{device}#{fingerprint}:{token}'

    def remove(self, kind, key):
        def remove(data):
            if key not in data[kind]:
                raise ValueError('Unknown ID.')
            del data[kind][key]
            if kind == 'roots':
                for device in data['devices'].values():
                    if key in device['roots']:
                        device['roots'].remove(key)
        self.update(remove)
