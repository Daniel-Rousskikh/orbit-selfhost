"""Owner-enrolled HTTPS API. No browser sessions, redirects, ambient credentials, or shell tools."""
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import errno
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
import re
import socket
from socketserver import ThreadingMixIn
import ssl
import threading
import time
from urllib.parse import parse_qs, urlsplit

from .files import CHUNK, Digests, Problem, fingerprint, listing, open_file
from .state import TOKEN_RE

TEXT_LIMIT = 65536


class PersonalServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 12

    def __init__(self, bind, port, store):
        addr = ipaddress.ip_address(bind)
        if addr.is_unspecified or addr.is_multicast or '%' in bind:
            raise ValueError('Bind to a specific local LAN, VPN, or loopback IP address.')
        self.address_family = socket.AF_INET6 if addr.version == 6 else socket.AF_INET
        self.store = store
        store.load()
        for f in (store.key, store.cert):
            store.assert_private_file(f)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(store.cert, store.key)
        self.digest = Digests()
        self.slots = threading.BoundedSemaphore(12)
        self.clip_lock = threading.Lock()
        self.clipboard = None
        super().__init__((bind, port), Handler)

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
        # A slow TLS peer cannot block the accept loop or consume unlimited threads.
        try:
            request.settimeout(8)
            with self.tls.wrap_socket(request, server_side=True) as encrypted:
                def end_incomplete_request():
                    with contextlib.suppress(OSError):
                        encrypted.shutdown(socket.SHUT_RDWR)
                # socket timeouts alone extend on every incoming byte. Bound the entire
                # header/body phase while leaving authorized long downloads unbounded.
                deadline = threading.Timer(15, end_incomplete_request)
                deadline.daemon = True
                encrypted.request_deadline = deadline
                deadline.start()
                try:
                    self.finish_request(encrypted, address)
                    if getattr(encrypted, 'rejected_upload', False):
                        # Half-close after writing an early rejection. Closing with an unread
                        # upload can otherwise reset TCP before the client receives its 403.
                        # shutdown() leaves only raw TLS records, which are discarded.
                        encrypted.shutdown(socket.SHUT_WR)
                        until = time.monotonic() + 0.25
                        remaining = 512 * 1024
                        while remaining and time.monotonic() < until:
                            encrypted.settimeout(max(0.001, until - time.monotonic()))
                            data = encrypted.recv(min(remaining, 16384))
                            if not data:
                                break
                            remaining -= len(data)
                finally:
                    deadline.cancel()
        except (OSError, TimeoutError):
            pass
        finally:
            request.close()
            self.slots.release()

    def server_close(self):
        self.digest.closed.set()
        with self.clip_lock:
            self.clipboard = None
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'Orbit Personal'
    sys_version = ''

    def log_message(self, *_):
        # Headers, URLs and bodies can contain personal data. The service has no access log.
        pass

    def send_error(self, code, message=None, explain=None):
        self.send_json(code, {'error': 'Invalid request.'})

    def send_json(self, code, value, headers=None):
        if self.command == 'PUT' and code >= 400:
            self.connection.rejected_upload = True
        body = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for key, val in (headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def token_hash(self):
        values = self.headers.get_all('Authorization') or []
        if len(values) != 1 or not values[0].startswith('Bearer ') or not TOKEN_RE.fullmatch(values[0][7:]):
            raise Problem(401, 'Device pairing required.')
        return hashlib.sha256(values[0][7:].encode('ascii')).hexdigest()

    def access(self, scope=None, root_id=None):
        data = self.server.store.load()
        for device, rule in data['devices'].items():
            if hmac.compare_digest(rule['token_hash'], self.credential):
                if scope and scope not in rule['grants']:
                    raise Problem(403, 'This device has no grant for that action.')
                if root_id is not None and (root_id not in rule['roots'] or root_id not in data['roots']):
                    raise Problem(403, 'This folder is not approved for this device.')
                return data, device, rule
        raise Problem(401, 'This personal device pairing is invalid or revoked.')

    def handle_api(self):
        self.started_body = False
        try:
            if self.headers.get('Origin') is not None or self.headers.get('Transfer-Encoding'):
                raise Problem(400, 'Only native requests with a defined length are accepted.')
            self.credential = self.token_hash()
            if self.command in ('GET', 'HEAD'):
                self.connection.request_deadline.cancel()
            target = urlsplit(self.path)
            if target.scheme or target.netloc or target.fragment or len(self.path) > 16384:
                raise Problem(400, 'Invalid URL.')
            if target.path in ('/v1/files', '/v1/content') and self.command in ('GET','HEAD'):
                params = parse_qs(target.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2,
                                  encoding='utf-8', errors='strict')
                if set(params) - {'root','path'} or 'root' not in params or any(len(v) != 1 for v in params.values()):
                    raise Problem(400, 'Specify one approved root and relative path.')
                root_id = params['root'][0]
                data, _, _ = self.access('files', root_id)
                root = data['roots'][root_id]
                path = params.get('path', [''])[0]
                if target.path == '/v1/content':
                    self.content(root, root_id, path)
                elif self.command == 'GET':
                    self.send_json(200, {'entries': listing(root, path)})
                else:
                    raise Problem(405, 'Use GET for folder listings.')
                return
            if target.query:
                raise Problem(400, 'Unexpected query parameters.')
            if target.path == '/v1/info' and self.command == 'GET':
                data, device, rule = self.access()
                roots = [{'id': k, 'name': v['name']} for k,v in data['roots'].items() if k in rule['roots']]
                self.send_json(200, {'name': data['name'], 'deviceId': device, 'grants': rule['grants'], 'roots': roots})
            elif target.path == '/v1/clipboard' and self.command in ('PUT','GET'):
                self.clip()
            else:
                self.access()
                raise Problem(404, 'Unknown personal API operation.')
        except Problem as err:
            if not self.started_body:
                self.send_json(err.code, {'error': str(err)}, err.headers)
        except (ValueError, RecursionError):
            if not self.started_body:
                self.send_json(400, {'error': 'Invalid request or host profile.'})
        except OSError as err:
            if self.started_body or isinstance(err, ConnectionError):
                return
            code = 404 if err.errno in (errno.ENOENT,errno.ENOTDIR) else 403 if err.errno in (errno.EACCES,errno.ELOOP,errno.EPERM) else 500
            self.send_json(code, {'error': 'The requested item is unavailable.'})

    do_GET = do_HEAD = do_PUT = handle_api

    def clip(self):
        if self.command == 'PUT':
            self.access('clipboard')
            if self.headers.get_content_type() != 'application/json':
                raise Problem(415, 'Send UTF-8 JSON.')
            lengths = self.headers.get_all('Content-Length') or []
            if len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,8}', lengths[0]):
                raise Problem(411, 'A content length is required.')
            length = int(lengths[0])
            if length > TEXT_LIMIT * 6 + 64:
                raise Problem(413, 'Clipboard text must fit in 64 KiB of UTF-8.')
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise Problem(400, 'Incomplete request.')
            self.connection.request_deadline.cancel()
            value = json.loads(raw.decode('utf8'))
            if not isinstance(value, dict) or set(value) != {'text'} or not isinstance(value['text'], str):
                raise Problem(400, 'Supply a plain-text string.')
            if len(value['text'].encode('utf8')) > TEXT_LIMIT:
                raise Problem(413, 'Clipboard text must fit in 64 KiB of UTF-8.')
            self.access('clipboard')
            with self.server.clip_lock:
                self.server.clipboard = value['text']
            self.send_json(200, {'ok': True})
        else:
            self.access('clipboard')
            with self.server.clip_lock:
                text = self.server.clipboard
            if text is None:
                raise Problem(404, 'No text has been sent to this host yet.')
            self.send_json(200, {'text': text})

    def content(self, root, root_id, path):
        allowed = lambda: self.access('files', root_id)
        with open_file(root, path) as (fd, info):
            result = self.server.digest.get(fd, info, allowed)
            if isinstance(result, dict):
                self.send_json(202, result, {'Retry-After':'1'})
                return
            etag = '"' + result + '"'
            ranges = self.headers.get_all('Range') or []
            matches = self.headers.get_all('If-Match') or []
            if matches and matches != [etag]:
                raise Problem(412, 'The source changed. Restart this transfer.')
            size = info.st_size
            first, end = 0, size - 1
            if ranges:
                if not matches:
                    raise Problem(428, 'Use the previous ETag in If-Match to resume.')
                match = re.fullmatch(r'bytes=([0-9]{1,16})-([0-9]{0,16})', ranges[0]) if len(ranges) == 1 else None
                if match:
                    first = int(match[1])
                    if match[2]:
                        end = min(int(match[2]), end)
                if not match or first > end or first >= size:
                    raise Problem(416, 'Unsatisfiable byte range.', {'Content-Range':f'bytes */{size}'})
            allowed()
            if fingerprint(os.fstat(fd)) != fingerprint(info):
                raise Problem(409, 'The source changed. Select the file again.')
            self.send_response(206 if ranges else 200)
            self.send_header('Content-Type','application/octet-stream')
            self.send_header('Content-Disposition','attachment')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('X-Orbit-SHA256', result)
            self.send_header('ETag', etag)
            self.send_header('Accept-Ranges','bytes')
            self.send_header('Content-Length', str(end-first+1))
            if ranges:
                self.send_header('Content-Range', f'bytes {first}-{end}/{size}')
            self.started_body = True
            self.end_headers()
            if self.command == 'HEAD':
                return
            offset, next_check = first, 0.0
            while offset <= end and not self.server.digest.closed.is_set():
                if time.monotonic() >= next_check:
                    allowed()
                    if fingerprint(os.fstat(fd)) != fingerprint(info):
                        return
                    next_check = time.monotonic() + 0.25
                block = os.pread(fd, min(CHUNK, end-offset+1), offset)
                if not block:
                    return
                self.wfile.write(block)
                offset += len(block)
