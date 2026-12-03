"""Run personal and guest Sunshine instances without a coordination service."""
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import fcntl
import getpass
import hashlib
import json
import ipaddress
import os
from pathlib import Path
import secrets
import select
import shutil
import signal
import stat
import socket
import ssl
import subprocess
import sys
import tempfile
import time

from . import host_install


def resolve_engine(path):
    if path is None:
        local = host_install.ROOT / '.orbit-install'
        if not local.is_dir() or local.is_symlink():
            raise ValueError('Run install-host first, or choose your own executable with --sunshine PATH.')
        entry = host_install.artifact()
        path = local / ('Sunshine.app' if sys.platform == 'darwin' else entry['file'])
        if local.stat().st_uid != os.getuid() or local.stat().st_mode & 0o022 or path.is_symlink():
            raise ValueError('The managed host installation is not privately controlled.')
        if sys.platform == 'darwin':
            host_install.verify_mac(path)
        else:
            host_install.verify_file(path, entry)
    path = path.expanduser().resolve()
    if path.suffix == '.app':
        path /= 'Contents/MacOS/Sunshine'
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError('Sunshine executable could not be found.')
    return path


def private_directory(path):
    path = path.expanduser().absolute()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    entry = path.lstat()
    if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.getuid() or entry.st_mode & 0o077:
        raise ValueError('Host state needs a private directory you own (mode 0700).')
    return path.resolve()


def write_atomic(path, data):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def prepare(root, guest, password_prompt=getpass.getpass):
    # Reserve config delimiters in path values so a directory name cannot change the policy.
    if any(c in str(root) for c in '\r\n#[]'):
        raise ValueError('Choose a host directory without configuration delimiters.')
    marker = root / '.orbit-host-v1'
    if not marker.exists():
        if any(p.name != 'session.lock' for p in root.iterdir()):
            raise ValueError('Choose an empty directory or an existing Orbit host profile.')
        with marker.open('x') as owner:
            owner.write('Orbit local host profile v1\n')
    if not guest and not (root / '.gitignore').exists():
        write_atomic(root / '.gitignore', '*\n')
    creds = root / 'admin.json'
    if not creds.exists():
        if not sys.stdin.isatty() and password_prompt is getpass.getpass:
            raise ValueError('Run the first host setup or a guest share in an interactive terminal.')
        password = password_prompt('Choose a local Sunshine admin password (12+ characters): ')
        if len(password) < 12:
            raise ValueError('Use at least 12 characters for the admin password.')
        if password != password_prompt('Confirm the local admin password: '):
            raise ValueError('Passwords differ.')
        # Sunshine v2026.914 stores its salted SHA-256 in reverse byte order as uppercase hex.
        salt = secrets.token_hex(16)
        digest = hashlib.sha256((password + salt).encode()).digest()[::-1].hex().upper()
        write_atomic(creds, json.dumps({'username': 'orbit', 'salt': salt, 'password': digest}))
    apps = root / 'apps.json'
    if guest or not apps.exists():
        write_atomic(apps, json.dumps({'env': {}, 'apps': [{'name': 'Desktop'}]}))
    settings = {'port': 57989 if guest else 47989, 'sunshine_name': 'Orbit Guest' if guest else 'Orbit',
                'origin_web_ui_allowed': 'pc', 'upnp': 'disabled', 'system_tray': 'disabled',
                'lan_encryption_mode': 2, 'wan_encryption_mode': 2, 'install_steam_audio_drivers': 'disabled',
                'file_apps': apps, 'file_state': root / 'pairings.json', 'credentials_file': creds,
                'pkey': root / 'host.key', 'cert': root / 'host.crt', 'log_path': root / 'sunshine.log'}
    config = root / 'sunshine.conf'
    if guest or not config.exists():
        write_atomic(config, ''.join(f'{key} = {value}\n' for key, value in settings.items()))
    return config


def isolated_environment(root):
    env = os.environ.copy()
    if sys.platform == 'darwin':
        env['HOME'] = str(root)
    else:
        env['CONFIGURATION_DIRECTORY'] = str(root)
        env['SUNSHINE_MIGRATE_CONFIG'] = '0'
    return env


@contextlib.contextmanager
def session_lock(directory, filename):
    fd = os.open(directory / filename, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Host lock must be a private file owned by you.')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another Orbit session is using this host profile or guest port.')
        yield


def admin_endpoint(config, root):
    # Sunshine keeps the first value when a key appears more than once.
    values = {}
    for line in config.read_text().splitlines():
        key, sep, value = line.partition('#')[0].partition('=')
        if sep:
            values.setdefault(key.strip(), value.strip())
    port = int(values.get('port', '47989').strip('"'), 0)
    if not 1024 <= port <= 65514:
        raise ValueError('Set a Sunshine base port between 1024 and 65514.')
    cert = Path(values.get('cert', 'credentials/cacert.pem'))
    if not cert.is_absolute():
        appdata = root / ('.config/sunshine' if sys.platform == 'darwin' else 'sunshine')
        cert = appdata / cert
    bind = values.get('bind_address') or '127.0.0.1'
    address = ipaddress.ip_address(bind)
    if address.is_unspecified:
        address = ipaddress.ip_address('::1' if address.version == 6 else '127.0.0.1')
    if not address.is_loopback:
        # Only probe an address assigned to this host. No credentials are transmitted.
        with socket.socket(socket.AF_INET6 if address.version == 6 else socket.AF_INET) as check:
            check.bind((str(address), 0))
    return str(address), port, cert


def is_ready(endpoint):
    address, port, cert = endpoint
    try:
        expected = ssl.PEM_cert_to_DER_cert(cert.read_text(encoding='ascii'))
        context = ssl.create_default_context(cafile=str(cert))
        context.check_hostname = False  # Sunshine generates its own certificate for this profile.
        with socket.create_connection((address, port + 1), timeout=0.4) as raw:
            with context.wrap_socket(raw) as tls:
                return secrets.compare_digest(tls.getpeercert(binary_form=True), expected)
    except (OSError, ValueError):
        return False


def print_ready(endpoint, root):
    address, port, _ = endpoint
    name = 'localhost' if ipaddress.ip_address(address).is_loopback else address
    if ':' in name:
        name = f'[{name}]'
    print(f'Local host administration: https://{name}:{port + 1} (username orbit).\n'
          f'Add this host in Moonlight using its LAN/VPN address and port {port}. '
          'Approve the matching device and PIN in the local admin page.\n'
          f'Host log: {root / "sunshine.log"}\nPress Ctrl-C to stop.', flush=True)


def report_failure(root, reason):
    print(reason, file=sys.stderr)
    try:
        with (root / 'console.log').open('rb') as log:
            log.seek(max(log.seek(0, os.SEEK_END) - 8192, 0))
            lines = log.read().decode(errors='replace').splitlines()
        errors = [line for line in lines if any(word in line.lower() for word in ('error:', 'fatal:', 'failed'))]
        for line in errors[-3:]:
            print(''.join(c for c in line[:240] if c.isprintable()), file=sys.stderr)
    except OSError:
        pass


def signal_engine(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Darwin may report EPERM when only the exited group leader is left.
        # Its direct parent verifies termination with wait() before returning.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, sig)
        return False


def stop_engine(pid):
    if signal_engine(pid, signal.SIGTERM):
        time.sleep(0.5)
    signal_engine(pid, signal.SIGKILL)


def expired(start, seconds):
    return seconds is not None and max(time.monotonic() - start[0], time.time() - start[1]) >= seconds


# Start in an empty, private working directory with an independent process group.
# The executable may run only after its watchdog exists. If the launcher dies
# during startup, closing the final write end of the gate releases this child.
WAIT_FOR_WATCHDOG = '''import os, sys
fd = int(sys.argv[1]); ready = os.read(fd, 1); os.close(fd)
if ready == b'1': os.execv(sys.argv[2], sys.argv[2:])
sys.exit(1)
'''


def watch(pid, gate, lifeline, start, seconds, owner_pid, guest_root):
    stopped = False

    def stop(_signum, _frame):
        nonlocal stopped
        stopped = True

    try:
        os.setsid()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGHUP, stop)
        if not select.select([lifeline], [], [], 0)[0]:
            os.write(gate, b'1')
        os.close(gate)
        while not stopped and not expired(start, seconds):
            if select.select([lifeline], [], [], 0.1)[0]:
                break
    finally:
        stop_engine(pid)
        if guest_root is not None and os.getppid() != owner_pid:
            shutil.rmtree(guest_root, ignore_errors=True)


def supervise(engine, config, root, owner_pipe=None, seconds=None, *, endpoint=None, guest=False):
    start = (time.monotonic(), time.time())
    gate_r, gate_w = os.pipe()
    life_r, life_w = os.pipe()
    child = None
    watchdog = None
    stopped = False

    def stop(_signum, _frame):
        nonlocal stopped
        stopped = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        with (root / 'console.log').open('ab') as log:
            child = subprocess.Popen([sys.executable, '-I', '-S', '-c', WAIT_FOR_WATCHDOG,
                                      str(gate_r), engine, config], pass_fds=(gate_r,),
                                     env=isolated_environment(root), cwd=root, start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        owner_pid = os.getpid()
        watchdog = os.fork()
        if watchdog == 0:
            os.close(life_w)
            os.close(gate_r)
            try:
                watch(child.pid, gate_w, life_r, start, seconds, owner_pid, root if guest else None)
            except BaseException:
                os._exit(1)
            os._exit(0)
        os.close(gate_r); gate_r = None
        os.close(gate_w); gate_w = None
        os.close(life_r); life_r = None
        ready = endpoint is None
        while not stopped and not expired(start, seconds):
            if owner_pipe is not None and select.select([owner_pipe], [], [], 0)[0]:
                break
            if os.waitpid(watchdog, os.WNOHANG)[0]:
                watchdog = None
                if not expired(start, seconds):
                    report_failure(root, 'Host watchdog stopped. Closing the streaming session.')
                    return 1
                break
            status = child.poll()
            if status is not None:
                if status or not ready:
                    report_failure(root, f'Sunshine exited with status {status}. Check desktop permissions and ports.')
                return 0 if status == 0 and ready else 1
            if not ready:
                if is_ready(endpoint):
                    print_ready(endpoint, root)
                    ready = True
                elif time.monotonic() - start[0] > 30:
                    report_failure(root, 'Could not verify this host’s administration endpoint. Check ports and the host log.')
                    return 1
            time.sleep(0.1)
        return 0
    finally:
        for fd in (life_w, life_r, gate_w, gate_r):
            if fd is not None:
                os.close(fd)
        if child is not None:
            stop_engine(child.pid)
            child.wait(timeout=3)
        if watchdog:
            until = time.monotonic() + 2
            while not os.waitpid(watchdog, os.WNOHANG)[0]:
                if time.monotonic() >= until:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(watchdog, signal.SIGKILL)
                    os.waitpid(watchdog, 0)
                    break
                time.sleep(0.05)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def run_host(args):
    engine = resolve_engine(args.sunshine)
    guest = args.command == 'share'
    if guest and not 1 <= args.minutes <= 240:
        raise ValueError('Choose a guest session duration from 1 to 240 minutes.')
    os.umask(0o077)
    with contextlib.ExitStack() as stack:
        if guest:
            locks = private_directory(Path.home() / '.local/share/orbit-host-locks')
            stack.enter_context(session_lock(locks, 'guest-57989.lock'))
            print(f'This shares your current desktop, including keyboard and mouse control, for up to '
                  f'{args.minutes} minutes from host launch. Ending the stream cannot undo actions taken on the desktop.',
                  flush=True)
            path = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='orbit-guest-')))
        else:
            path = args.state
        root = private_directory(path)
        stack.enter_context(session_lock(root, 'session.lock'))
        config = prepare(root, guest)
        return supervise(engine, config, root, seconds=60 * args.minutes if guest else None,
                         endpoint=admin_endpoint(config, root), guest=guest)
