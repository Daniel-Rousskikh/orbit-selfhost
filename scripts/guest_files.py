"""A temporary, mutually authenticated read-only file or folder grant."""
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import errno
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import select
import socket
from socketserver import ThreadingMixIn
import ssl
import stat
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from personal import files
from . import guest_session


def add_arguments(commands):
    guest = commands.add_parser('guest-file', help='share one file or folder read-only with one approved guest')
    guest.add_argument('item', type=Path, help='file or dedicated folder')
    guest.add_argument('--name', required=True, help='your label for the guest')
    guest.add_argument('--certificate', required=True, type=Path, help='guest public certificate')
    guest.add_argument('--fingerprint', required=True, help='guest certificate SHA-256 from a trusted channel')
    guest.add_argument('--bind', required=True, help='specific local private LAN, VPN or loopback IPv4 address')
    guest.add_argument('--port', type=int, default=58443, help='guest file port (default 58443)')
    guest.add_argument('--minutes', type=int, default=10, help='duration from 1 to 60 minutes (default 10)')
    guest.add_argument('--host-card', type=Path, default=Path('orbit-guest-file.json'),
                       help='new file to receive the public host card')


class Scope:
    def __init__(self, path, root, item_type, version):
        self.path = path
        self.root = root
        self.item_type = item_type
        self.version = version

    def current(self):
        if self.item_type == 'directory':
            with files.directory(self.root, []):
                return
        with self.open_file(''):
            pass

    def listing(self, relative):
        if self.item_type != 'directory':
            raise files.Problem(403, 'This approval covers a single file.')
        return files.listing(self.root, relative)

    @contextlib.contextmanager
    def open_file(self, relative):
        if self.item_type == 'file':
            if relative:
                raise files.Problem(403, 'This approval covers only the selected file.')
            relative = self.path.name
        with files.open_file(self.root, relative) as (fd, info):
            if self.version is not None and files.fingerprint(info) != self.version:
                raise files.Problem(409, 'The selected file changed. Ask the owner for a new approval.')
            yield fd, info


@contextlib.contextmanager
def selected_item(item):
    """Anchor the approved object until close, including during the owner's confirmation."""
    item = item.expanduser().absolute()
    if item.is_symlink():
        raise ValueError('Select the original item directly.')
    item = item.resolve(strict=True)
    if not all(files.valid_name(part) for part in item.parts[1:]) or not item.name:
        raise ValueError('Choose a visible file or dedicated folder with a printable path.')
    directory = item.is_dir()
    home, temporary = Path.home().resolve(), Path(tempfile.gettempdir()).resolve()
    if directory and any(item == protected or item in protected.parents for protected in (home, temporary)):
        raise ValueError('Choose a dedicated folder below the home or temporary directory, or on another volume.')
    root_path = item if directory else item.parent
    fd = files.open_approved_root(str(root_path))
    try:
        info = os.fstat(fd)
        root = {'path': str(root_path), 'dev': info.st_dev, 'ino': info.st_ino}
        if sys.platform.startswith('linux'):
            root['mount_id'] = files.linux_mount_id(fd)
        if directory:
            yield Scope(item, root, 'directory', None)
        else:
            with files.open_file(root, item.name) as (_, selected):
                yield Scope(item, root, 'file', files.fingerprint(selected))
    except files.Problem as error:
        raise ValueError(str(error)) from error
    finally:
        os.close(fd)


class GuestFileServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, scope, tls, guest_digest, seconds):
        self.scope, self.tls, self.guest_digest = scope, tls, guest_digest
        self.deadline = time.monotonic() + seconds
        self.wall_deadline = time.time() + seconds
        self.digest = files.Digests()
        self.slots = threading.BoundedSemaphore(6)
        self.lock = threading.Lock()
        self.connections = set()
        super().__init__(address, GuestFileHandler)

    def remaining(self):
        return min(self.deadline - time.monotonic(), self.wall_deadline - time.time())

    def check(self):
        if self.digest.closed.is_set() or self.remaining() <= 0:
            raise files.Problem(403, 'Guest access ended.')
        self.scope.current()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            with self.tls.wrap_socket(request, server_side=True, do_handshake_on_connect=False) as peer:
                with self.lock:
                    if self.digest.closed.is_set():
                        return
                    self.connections.add(peer)
                try:
                    peer.settimeout(max(0.01, min(5, self.remaining())))
                    peer.do_handshake()
                    observed = hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest()
                    if not hmac.compare_digest(observed, self.guest_digest):
                        return
                    self.finish_request(peer, address)
                finally:
                    with self.lock:
                        self.connections.discard(peer)
        except (OSError, files.Problem):
            pass
        finally:
            request.close()
            self.slots.release()

    def server_close(self):
        self.digest.closed.set()
        with self.lock:
            for peer in self.connections:
                with contextlib.suppress(OSError):
                    peer.shutdown(socket.SHUT_RDWR)
        super().server_close()


class GuestFileHandler(BaseHTTPRequestHandler):
    server_version = 'Orbit Guest Files'
    sys_version = ''

    def log_message(self, *_):
        pass

    def send_json(self, code, value, headers=None):
        payload = json.dumps(value, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def send_error(self, code, message=None, explain=None):
        self.send_json(code, {'error': 'Request unavailable.'})

    def do_GET(self):
        self.streaming = False
        try:
            self.server.check()
            if self.headers.get('Origin') is not None or self.headers.get('Transfer-Encoding'):
                raise files.Problem(403, 'Use the approved native guest client.')
            target = urlsplit(self.path)
            if target.scheme or target.netloc or target.fragment or len(self.path) > 16384:
                raise ValueError('Invalid path')
            query = parse_qs(target.query, keep_blank_values=True, strict_parsing=True,
                             max_num_fields=1, encoding='utf-8', errors='strict') if target.query else {}
            if set(query) - {'path'}:
                raise ValueError('Invalid query')
            path = query.get('path', [''])[0]
            if target.path == '/v1/files':
                entries = self.server.scope.listing(path)
                self.server.check()
                self.send_json(200, {'entries': entries})
            elif target.path == '/v1/content':
                self.send_content(path)
            else:
                raise files.Problem(404, 'Unknown guest file operation.')
        except files.Problem as error:
            if not self.streaming:
                self.send_json(error.code, {'error': str(error)}, error.headers)
        except ValueError:
            if not self.streaming:
                self.send_error(400)
        except OSError as error:
            if not self.streaming and error.errno not in (errno.EPIPE, errno.ECONNRESET):
                self.send_error(404)

    def send_content(self, path):
        with self.server.scope.open_file(path) as (fd, info):
            version = files.fingerprint(info)
            def still_approved():
                self.server.check()
                with self.server.scope.open_file(path) as (_, named):
                    if files.fingerprint(named) != version:
                        raise files.Problem(409, 'The selected file changed.')
            result = self.server.digest.get(fd, info, still_approved)
            if isinstance(result, dict):
                self.send_json(202, result, {'Retry-After': '1'})
                return
            still_approved()
            if files.fingerprint(os.fstat(fd)) != version:
                raise files.Problem(409, 'The selected file changed.')
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', 'attachment')
            self.send_header('Content-Length', str(info.st_size))
            self.send_header('X-Orbit-SHA256', result)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.streaming = True
            self.end_headers()
            offset = 0
            while offset < info.st_size:
                still_approved()
                if files.fingerprint(os.fstat(fd)) != version:
                    return
                data = os.pread(fd, min(files.CHUNK, info.st_size - offset), offset)
                if not data:
                    return
                self.wfile.write(data)
                offset += len(data)


def host_tls(directory, guest_pem):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    # Trust this explicitly approved end entity. Python 3.9 omits the named
    # constant even on LibreSSL/OpenSSL builds implementing X509_V_FLAG_PARTIAL_CHAIN.
    context.verify_flags |= getattr(ssl, 'VERIFY_X509_PARTIAL_CHAIN', 0x80000)
    context.load_verify_locations(cadata=guest_pem)
    context.load_cert_chain(directory / 'host.crt', directory / 'host.key')
    return context


def run(args):
    if sys.platform not in ('darwin', 'linux'):
        raise ValueError('Hosting a guest file requires macOS or Linux.')
    name, bind = guest_session.validate_guest(args.name, args.bind, args.minutes, args.port, min_port=1024)
    guest_pem = guest_session.read_certificate(args.certificate, args.fingerprint)
    fingerprint = guest_session.fingerprint_of(guest_pem)
    card_path = args.host_card.expanduser().absolute()
    if not card_path.parent.is_dir() or os.path.lexists(card_path):
        raise ValueError('Choose an unused host-card path in an existing directory.')
    owner_process = os.getppid()
    try:
        with selected_item(args.item) as scope:
            if scope.item_type == 'directory' and scope.path in card_path.resolve().parents:
                raise ValueError('Save the host card outside the shared folder.')
            warning = ('This guest can list and save visible files in this folder and its subfolders, '
                       'including files added during this session.' if scope.item_type == 'directory' else
                       'This guest can download this version of the selected file.')
            guest_session.require_confirmation(
                f'Guest: {name}\nGuest certificate SHA-256: {fingerprint}\n'
                f'Selected {scope.item_type}: {scope.path}\nRead-only access for up to {args.minutes} minute(s) '
                f'on {bind}:{args.port}.\n{warning}\nCopies the guest receives can be kept or forwarded.\n'
                'Desktop, clipboard, shell and MCP are outside this approval.\n'
                'Compare the fingerprint with your guest over a trusted channel before approving.', 'SHARE FILES')
            approved_at = time.monotonic()
            approved_wall = time.time()
            if os.getppid() != owner_process or os.tcgetpgrp(sys.stdin.fileno()) != os.getpgrp():
                raise ValueError('Keep the approval terminal in the foreground.')
            scope.current()
            with tempfile.TemporaryDirectory(prefix='orbit-guest-tls-') as tmp:
                host = guest_session.create_host_identity(Path(tmp))
                tls = host_tls(Path(tmp), guest_pem)
            elapsed = max(time.monotonic() - approved_at, time.time() - approved_wall)
            remaining = 60 * args.minutes - elapsed
            if remaining <= 0:
                raise ValueError('The approval expired during setup.')
            with GuestFileServer((str(bind), args.port), scope, tls, fingerprint, remaining) as server:
                card = {'version': 1, 'kind': 'files', 'name': 'Orbit Guest Files', 'address': str(bind),
                        'port': args.port, 'certificate': host, 'item': {'name': scope.path.name, 'type': scope.item_type}}
                guest_session.publish_card(card_path, card)
                print(f'Read-only guest access is active for {name}. Send them {card_path}.\n'
                      f'Host SHA-256: {guest_session.fingerprint_of(host)}\n'
                      'Compare that fingerprint over a trusted channel. Press Enter or Ctrl-C to revoke.', flush=True)
                server.timeout = 0.25
                while server.remaining() > 0 and os.getppid() == owner_process:
                    if os.tcgetpgrp(sys.stdin.fileno()) != os.getpgrp():
                        break
                    ready, _, _ = select.select([sys.stdin, server], [], [], min(0.25, max(0, server.remaining())))
                    if sys.stdin in ready:
                        break
                    if server in ready:
                        server.handle_request()
            print('Guest file access ended.', flush=True)
    except files.Problem as error:
        raise ValueError(str(error)) from error
    return 0
