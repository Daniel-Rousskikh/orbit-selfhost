#!/usr/bin/env python3
"""Use an independently approved Orbit guest invitation on macOS or Linux."""
# SPDX-License-Identifier: GPL-3.0-only
import argparse
import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
import uuid

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__' and sys.platform not in ('darwin', 'linux'):
    sys.exit('Orbit guest access is available on macOS and Linux.')
sys.path.insert(0, str(ROOT))
from scripts.host_session import private_directory, session_lock
from scripts.guest_session import PRIVATE_NETWORKS

DEFAULT_STATE = Path.home() / '.local/share/orbit-guest-client'
MAX_FILE = 1024**4
MAX_JSON = 4 * 1024 * 1024


def public_digest(pem):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def read_regular(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Choose a regular file.')
        data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError('The file is too large.')
        return data


def identity(state, create=False):
    state = private_directory(state)
    folder = state / 'identity'
    with session_lock(state, 'identity.lock'):
        if create and not folder.exists():
            # Publish a complete identity together, so an interrupted first setup can be retried.
            if set(p.name for p in state.iterdir()) - {'identity.lock', '.gitignore'}:
                raise ValueError('Choose an empty dedicated guest identity directory.')
            if not os.path.lexists(state / '.gitignore'):
                with (state / '.gitignore').open('x') as f:
                    f.write('*\n')
            with tempfile.TemporaryDirectory(dir=state) as temp:
                pair = Path(temp) / 'new'
                pair.mkdir(mode=0o700)
                config = Path(temp) / 'cert.conf'
                config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=guest\n'
                                  '[dn]\nCN=Orbit Guest Device\n[guest]\nbasicConstraints=critical,CA:FALSE\n'
                                  'keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=clientAuth\n'
                                  'subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
                subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '365',
                                '-config', str(config), '-keyout', str(pair/'key.pem'), '-out', str(pair/'cert.pem')],
                               check=True, capture_output=True, timeout=45)
                pair.rename(folder)
        if not folder.exists():
            raise ValueError('Create this guest identity with the identity command first.')
        private_directory(folder)
        for name in ('key.pem', 'cert.pem'):
            info = (folder/name).lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
                raise ValueError('Guest identity files must be private and owned by you.')
    return folder


def export_identity(pair, out):
    certificate = read_regular(pair/'cert.pem', 32768)
    with out.open('xb') as f:
        f.write(certificate)
    print(f'Public guest certificate: {out}\nGuest device SHA-256: {public_digest(certificate.decode("ascii"))}\n'
          'Give the host the public certificate. Confirm the fingerprint through a separate trusted channel.')


def component(value):
    return isinstance(value, str) and 0 < len(value) <= 255 and value.isprintable() and not value.startswith('.') and not any(c in value for c in '/\\')


def read_card(path, fingerprint, kind):
    card = json.loads(read_regular(path, 65536))
    if not isinstance(card, dict) or card.get('version') != 1 or card.get('kind') != kind:
        raise ValueError(f'Choose a version 1 {kind} guest invitation.')
    certificate = card.get('certificate')
    if not isinstance(certificate, str) or not re.fullmatch(
            r'-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*', certificate):
        raise ValueError('Invalid host certificate in the invitation.')
    # Canonical PEM is safe both as an SSL trust anchor and as a Qt INI byte array.
    card['certificate'] = ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(certificate))
    if not re.fullmatch('[0-9a-fA-F]{64}', fingerprint) or not secrets.compare_digest(
            public_digest(card['certificate']), fingerprint.lower()):
        raise ValueError('Host fingerprint mismatch. Verify this invitation directly with its owner.')
    address = ipaddress.ip_address(str(card.get('address')))
    if not any(address in net for net in PRIVATE_NETWORKS):
        raise ValueError('Guest sessions use a specific private LAN or VPN address.')
    card['address'] = str(address)
    if type(card.get('port')) is not int or not 1 <= card['port'] <= 65535:
        raise ValueError('Invalid guest host port.')
    if kind == 'desktop':
        card['uuid'] = str(uuid.UUID(str(card.get('uuid'))))
        if card.get('name') != 'Orbit Guest':
            raise ValueError('Invalid desktop guest host.')
    else:
        item = card.get('item')
        if not isinstance(item, dict) or item.get('type') not in ('directory','file') or not component(item.get('name')):
            raise ValueError('Invalid shared item.')
    return card


def executable(path):
    if path is None:
        local = ROOT.parent / 'On this Mac/Orbit.app'
        path = local if local.exists() else shutil.which('orbit')
        if not path:
            raise ValueError('Specify your Orbit desktop build with --orbit PATH.')
    path = Path(path).expanduser().resolve()
    if path.suffix == '.app':
        path = path / 'Contents/MacOS/Orbit'
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError('Orbit desktop executable was not found.')
    return path


def view(card, pair, program, list_only):
    program = executable(program)
    def qt_pem(value):
        return '@ByteArray(' + value.strip().replace('\n', r'\n') + r'\n)'
    with tempfile.TemporaryDirectory(prefix='orbit-guest-view-') as tmp:
        profile = Path(tmp)
        # Qt uses organizationDomain on macOS and organizationName on Linux.
        settings = profile / ('orbitlocal.org' if sys.platform == 'darwin' else 'Orbit Local') / 'Orbit.ini'
        settings.parent.mkdir(mode=0o700)
        settings.write_text(
            '[General]\n'
            + 'certificate=' + qt_pem(read_regular(pair/'cert.pem', 32768).decode('ascii')) + '\n'
            + 'key=' + qt_pem(read_regular(pair/'key.pem', 32768).decode('ascii')) + '\n'
            + 'uniqueid=' + secrets.token_hex(8) + '\n'
            + '[hosts]\nsize=1\n'
            + '1\\hostname=Orbit Guest\n'
            + '1\\uuid=' + card['uuid'] + '\n'
            + '1\\manualaddress=' + card['address'] + '\n'
            + '1\\manualport=' + str(card['port']) + '\n'
            + '1\\srvcert=' + qt_pem(card['certificate']) + '\n', encoding='ascii')
        command = ['list', card['uuid']] if list_only else ['stream', card['uuid'], 'Desktop']
        return subprocess.call([program, *command], env={**os.environ, 'ORBIT_PROFILE_DIR': str(profile)})


@contextlib.contextmanager
def response(card, pair, route, path):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=card['certificate'])
    ctx.load_cert_chain(pair/'cert.pem', pair/'key.pem')
    conn = http.client.HTTPSConnection(card['address'], card['port'], context=ctx, timeout=30)
    try:
        conn.connect()
        if conn.sock.getpeercert(binary_form=True) != ssl.PEM_cert_to_DER_cert(card['certificate']):
            raise ValueError('Host certificate changed. Request a new invitation.')
        conn.request('GET', '/v1/' + route + '?' + urlencode({'path': path}))
        reply = conn.getresponse()
        if reply.status not in (200, 202):
            raise ValueError(f'Guest host returned HTTP {reply.status}. Check the item, approval and expiry.')
        yield reply
    finally:
        conn.close()


def save(card, pair, remote, destination):
    if os.path.lexists(destination):
        raise ValueError('Choose a new destination. An existing file will be preserved.')
    preparing = False
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        with response(card, pair, 'content', remote) as reply:
            if reply.status == 200:
                size = int(reply.getheader('Content-Length', '-1'))
                digest = reply.getheader('X-Orbit-SHA256', '')
                if not 0 <= size <= MAX_FILE or not re.fullmatch('[a-f0-9]{64}', digest):
                    raise ValueError('Missing file verification information.')
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.orbit-download-', delete=False) as tmp:
                    try:
                        h = hashlib.sha256()
                        remaining = size
                        while remaining:
                            block = reply.read(min(1024*1024, remaining))
                            if not block:
                                raise ValueError('The transfer ended early. Request a new approval if it expired.')
                            h.update(block)
                            tmp.write(block)
                            remaining -= len(block)
                        if h.hexdigest() != digest:
                            raise ValueError('File verification failed.')
                        tmp.flush()
                        os.link(tmp.name, destination)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
                print(f'Saved {size} verified bytes to {destination}')
                return
        if not preparing:
            print('Preparing the selected file…', file=sys.stderr, flush=True)
            preparing = True
        time.sleep(1)
    raise ValueError('Preparation timed out. Ask the host for a new approval.')


def files(card, pair, path, destination):
    if path and (len(path) > 4096 or not all(component(p) for p in path.split('/'))):
        raise ValueError('Use a visible path relative to the shared folder.')
    item = card['item']
    if item['type'] == 'file' and path:
        raise ValueError('This invitation covers one file. Leave --path empty.')
    if destination is not None:
        return save(card, pair, path, destination)
    if item['type'] == 'file':
        print(f'Shared file: {item["name"]}. Use --save NEW_PATH to download it.')
        return
    with response(card, pair, 'files', path) as reply:
        data = reply.read(MAX_JSON + 1)
        if len(data) > MAX_JSON:
            raise ValueError('Directory response is too large.')
        listing = json.loads(data)
    if not isinstance(listing, dict) or not isinstance(listing.get('entries'), list):
        raise ValueError('Invalid directory listing.')
    for entry in listing['entries']:
        if not isinstance(entry, dict) or not component(entry.get('name')):
            raise ValueError('Invalid file entry.')
        if entry.get('type') == 'directory':
            print(f'folder\t-\t{entry["name"]}')
        elif entry.get('type') == 'file' and type(entry.get('size')) is int and 0 <= entry['size'] <= MAX_FILE:
            print(f'file\t{entry["size"]}\t{entry["name"]}')
        else:
            raise ValueError('Invalid file metadata.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    setup = commands.add_parser('identity', help='create a guest device identity and export its public certificate')
    setup.add_argument('--out', type=Path, required=True, help='new public certificate file for the host')
    desktop = commands.add_parser('view', help='open an approved view-only session using Orbit desktop')
    desktop.add_argument('--orbit', type=Path, help='your Orbit executable or .app')
    desktop.add_argument('--list', action='store_true', help='authenticate and list the shared desktop without streaming')
    browse = commands.add_parser('files', help='list an approved folder or save one verified file')
    browse.add_argument('--path', default='', help='path relative to the shared folder')
    browse.add_argument('--save', type=Path, help='new local destination for the selected file')
    for sub in (desktop, browse):
        sub.add_argument('card', type=Path, help='public invitation file from the host')
        sub.add_argument('--fingerprint', required=True, help='host SHA-256 from a separate trusted channel')
    for sub in (desktop, browse, setup):
        sub.add_argument('--state', default=DEFAULT_STATE, type=Path, help='private directory for your guest identity')
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == 'identity':
        export_identity(identity(args.state, create=True), args.out)
    else:
        card = read_card(args.card, args.fingerprint, 'desktop' if args.command == 'view' else 'files')
        pair = identity(args.state)
        if args.command == 'view':
            return view(card, pair, args.orbit, args.list)
        files(card, pair, args.path, args.save)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
        sys.exit(f'Orbit guest: {error}')
