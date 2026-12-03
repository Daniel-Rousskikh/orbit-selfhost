"""Run an owner-approved, expiring, view-only Sunshine instance."""
# SPDX-License-Identifier: GPL-3.0-only
import base64
import contextlib
import hashlib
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
import uuid

from . import host_install, host_session

GUEST_NAME = 'Orbit Guest'
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(block) for block in
                         ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
                          '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16'))


def add_arguments(commands):
    guest = commands.add_parser('guest', help='approve a temporary view-only desktop session for one guest identity')
    guest.add_argument('--name', required=True, help='your label for this guest')
    guest.add_argument('--certificate', type=Path, required=True, help='public Moonlight client certificate (PEM)')
    guest.add_argument('--fingerprint', required=True, help='guest certificate SHA-256 confirmed by a trusted channel')
    guest.add_argument('--bind', required=True, help='specific local LAN, VPN or loopback IPv4 address')
    guest.add_argument('--minutes', type=int, default=10, help='maximum duration, 1–60 minutes (default 10)')
    guest.add_argument('--port', type=int, default=57989, help='guest Sunshine base port (default 57989)')
    guest.add_argument('--sunshine', type=Path, help='pinned official Sunshine .app or AppImage')
    guest.add_argument('--host-card', type=Path, default=Path('orbit-guest-host.json'),
                       help='new file for the public guest-host identity (default orbit-guest-host.json)')


def fingerprint_of(certificate):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()


def read_certificate(path, fingerprint):
    """Accept exactly one real public X.509 certificate and its independently obtained digest."""
    if not re.fullmatch(r'[a-fA-F0-9]{64}', fingerprint):
        raise ValueError('Use the full 64-character SHA-256 fingerprint supplied by the guest.')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 32768:
            raise ValueError('Choose a regular public certificate file of at most 32 KiB.')
        raw = source.read(32769)
    pem = re.fullmatch(rb'\s*-----BEGIN CERTIFICATE-----\s+([A-Za-z0-9+/=\r\n]+?)\s+-----END CERTIFICATE-----\s*', raw)
    if not pem:
        raise ValueError('Expected exactly one PEM public certificate. Keep all private keys on the guest device.')
    der = base64.b64decode(re.sub(rb'\s+', b'', pem.group(1)), validate=True)
    if not secrets.compare_digest(hashlib.sha256(der).hexdigest(), fingerprint.lower()):
        raise ValueError('Guest certificate fingerprint does not match. No session was approved.')
    checked = subprocess.run(['openssl', 'x509', '-inform', 'DER', '-outform', 'DER'],
                             input=der, capture_output=True, timeout=10)
    if checked.returncode or checked.stdout != der:
        raise ValueError('Invalid X.509 guest certificate.')
    return ssl.DER_cert_to_PEM_cert(der)


def verified_engine(path):
    if path is None:
        return host_session.resolve_engine(None)
    path = path.expanduser().absolute()
    if path.is_symlink():
        raise ValueError('Choose the verified Sunshine package directly.')
    if sys.platform == 'darwin':
        if path.suffix != '.app':
            raise ValueError('Choose the pinned official Sunshine.app for guest sessions.')
        host_install.verify_mac(path)
    else:
        host_install.verify_file(path, host_install.artifact())
    return host_session.resolve_engine(path)


def create_host_identity(root):
    """Create a fresh, short-lived keypair in an owner-only, dedicated session directory."""
    if any(os.path.lexists(root / name) for name in ('host.key', 'host.crt')):
        raise ValueError('The temporary host identity paths must be unused.')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-nodes', '-days', '1',
                    '-subj', '/CN=Orbit Guest', '-keyout', str(root / 'host.key'), '-out', str(root / 'host.crt')],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    os.chmod(root / 'host.key', 0o600)
    return (root / 'host.crt').read_text(encoding='ascii')


def prepare_guest(root, name, certificate, bind, port):
    """Initialize only an empty, transient guest profile; no owner config is imported."""
    if any(c in str(root) for c in '\r\n#[]') or any(root.iterdir()):
        raise ValueError('Guest sessions need an empty temporary directory without configuration delimiters.')
    host_session.write_atomic(root / 'apps.json', json.dumps({'env': {}, 'apps': [{'name': 'Desktop'}]}))
    host_id = str(uuid.uuid4())
    device = {'name': name, 'cert': certificate, 'uuid': str(uuid.uuid4()), 'enabled': True}
    host_session.write_atomic(root / 'pairings.json', json.dumps({'root': {'uniqueid': host_id, 'named_devices': [device]}}))
    # Sunshine expects a salted SHA-256 verifier here. A random verifier with no generated
    # plaintext keeps its web administration and PIN approval inaccessible.
    host_session.write_atomic(root / 'admin.json', json.dumps({
        'username': 'orbit-guest-admin', 'salt': secrets.token_hex(16), 'password': secrets.token_hex(32).upper()}))
    host_certificate = create_host_identity(root)
    settings = {
        'sunshine_name': GUEST_NAME, 'port': port, 'address_family': 'ipv4', 'bind_address': bind,
        'origin_web_ui_allowed': 'pc', 'upnp': 'disabled', 'lan_encryption_mode': 2, 'wan_encryption_mode': 2,
        'keyboard': 'disabled', 'mouse': 'disabled', 'native_pen_touch': 'disabled', 'controller': 'disabled',
        'stream_audio': 'disabled', 'install_steam_audio_drivers': 'disabled', 'system_tray': 'disabled',
        'file_apps': root / 'apps.json', 'file_state': root / 'pairings.json', 'credentials_file': root / 'admin.json',
        'pkey': root / 'host.key', 'cert': root / 'host.crt', 'log_path': root / 'sunshine.log',
    }
    config = root / 'sunshine.conf'
    host_session.write_atomic(config, ''.join(f'{key} = {value}\n' for key, value in settings.items()))
    card = {'version': 1, 'kind': 'desktop', 'name': GUEST_NAME, 'uuid': host_id, 'address': bind, 'port': port,
            'certificate': host_certificate}
    return config, card


def require_confirmation(summary, word):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('Approve guest access in a foreground interactive terminal. Piped approvals are disabled.')
    print(summary, flush=True)
    try:
        approved = input(f'Type {word} to start this one session, or press Enter to cancel: ')
    except EOFError:
        approved = ''
    if approved != word:
        raise ValueError('Approval declined. Guest access did not start.')


def confirm_guest(name, fingerprint, minutes, bind, port):
    require_confirmation(
        f'Guest: {name}\nGuest device SHA-256: {fingerprint}\n'
        f'Scope: live video of your desktop, for up to {minutes} minute(s) on {bind}:{port}.\n'
        'Anything visible, including notifications and passwords, may be seen, copied or recorded.\n'
        'Hide private windows and notifications now. Compare the full guest fingerprint through a trusted channel.\n'
        'Audio and remote input are disabled. Files, clipboard, shell and MCP are outside this grant.\n'
        'Stay at this terminal. Press Enter or Ctrl-C to stop sharing immediately.', 'SHARE')


def publish_card(path, card):
    # Publish an already complete public card; never follow or replace an existing destination.
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as temp:
        try:
            json.dump(card, temp, indent=2)
            temp.write('\n')
            temp.flush()
            os.link(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def validate_guest(name, bind, minutes, port, *, min_port=1, max_port=65535):
    name = name.strip()
    if not name or len(name) > 64 or not name.isprintable():
        raise ValueError('Use a printable guest label between 1 and 64 characters.')
    if not 1 <= minutes <= 60 or not min_port <= port <= max_port:
        raise ValueError(f'Choose a duration of 1–60 minutes and a port of {min_port}–{max_port}.')
    address = ipaddress.ip_address(bind)
    if not any(address in net for net in PRIVATE_NETWORKS):
        raise ValueError('Bind the session to a specific loopback, LAN or private VPN IPv4 address.')
    return name, address


def run_guest(args):
    if os.name != 'posix' or sys.platform not in ('darwin', 'linux'):
        raise ValueError('Guest hosting requires macOS or Linux.')
    name, bind = validate_guest(args.name, args.bind, args.minutes, args.port, min_port=1029, max_port=65514)
    card_path = args.host_card.expanduser().absolute()
    if os.path.lexists(card_path) or not card_path.parent.is_dir():
        raise ValueError('Choose a new host-card filename inside an existing directory.')
    cert = read_certificate(args.certificate, args.fingerprint)
    engine = verified_engine(args.sunshine)
    os.umask(0o077)
    sessions = host_session.private_directory(Path.home() / '.local/share/orbit-guest')
    with host_session.session_lock(sessions, 'session.lock'):
        if not (sessions / '.gitignore').exists():
            host_session.write_atomic(sessions / '.gitignore', '*\n')
        confirm_guest(name, fingerprint_of(cert), args.minutes, str(bind), args.port)
        deadline = time.monotonic() + 60 * args.minutes
        wall_deadline = time.time() + 60 * args.minutes
        root = Path(tempfile.mkdtemp(prefix='session-', dir=sessions))
        try:
            config, card = prepare_guest(root, name, cert, str(bind), args.port)
            endpoint = host_session.admin_endpoint(config, root)

            def ready(_endpoint, _root):
                publish_card(card_path, card)
                print(f'GUEST VIEWING ENABLED for {name} on {bind}:{args.port}.\n'
                      f'Send the public host card to the approved guest: {card_path}\n'
                      f'Host certificate SHA-256: {fingerprint_of(card["certificate"])}\n'
                      'Confirm that fingerprint over a trusted channel. Press Enter or Ctrl-C to revoke this session.', flush=True)

            return host_session.supervise(engine, config, root, owner_pipe=sys.stdin.fileno(), endpoint=endpoint,
                                          deadline=deadline, wall_deadline=wall_deadline, on_ready=ready,
                                          cleanup_on_loss=root)
        finally:
            with contextlib.suppress(FileNotFoundError):
                shutil.rmtree(root)
            print('Guest session ended. A new session requires another approval.', flush=True)
