"""Test independently approved file sharing using disposable loopback TLS identities."""
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

if os.name == 'posix':
    from scripts import guest_client, guest_files, guest_session
    from personal import files


@unittest.skipUnless(os.name == 'posix' and shutil.which('openssl'), 'Unix file host with OpenSSL')
class GuestFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory()
        cls.base = Path(cls.workspace.name).resolve()
        cls.tls_dirs = {}
        for label in ('host', 'approved', 'other'):
            directory = cls.base / label
            directory.mkdir(mode=0o700)
            if label == 'host':
                guest_session.create_host_identity(directory)
            else:
                previous = os.umask(0o077)
                try:
                    directory = guest_client.identity(directory, create=True)
                finally:
                    os.umask(previous)
            cls.tls_dirs[label] = directory
        cls.guest_pem = (cls.tls_dirs['approved'] / 'cert.pem').read_text()
        cls.guest_digest = guest_session.fingerprint_of(cls.guest_pem)

    @classmethod
    def tearDownClass(cls):
        cls.workspace.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(temporary.cleanup)
        self.library = Path(temporary.name)
        self.note = self.library / 'note.txt'
        self.note.write_bytes(b'Hello from Orbit')

    @contextlib.contextmanager
    def running(self, item, *, seconds=30):
        with guest_files.selected_item(item) as scope:
            context = guest_files.host_tls(self.tls_dirs['host'], self.guest_pem)
            with guest_files.GuestFileServer(('127.0.0.1', 0), scope, context, self.guest_digest, seconds) as server:
                worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
                worker.start()
                try:
                    yield server
                finally:
                    server.shutdown()
                    worker.join(3)

    def client(self, server, identity='approved'):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.load_verify_locations(cafile=str(self.tls_dirs['host'] / 'host.crt'))
        if identity:
            directory = self.tls_dirs[identity]
            context.load_cert_chain(directory / 'cert.pem', directory / 'key.pem')
        return http.client.HTTPSConnection('127.0.0.1', server.server_port, context=context, timeout=3)

    def response(self, server, url, identity='approved', method='GET'):
        with contextlib.closing(self.client(server, identity)) as connection:
            connection.request(method, url)
            reply = connection.getresponse()
            return reply.status, reply.read(), reply.getheader('X-Orbit-SHA256')

    def test_exact_peer_required_and_scope_has_no_other_routes(self):
        with self.running(self.note) as host:
            for identity in (None, 'other'):
                with self.subTest(identity=identity), self.assertRaises((OSError, http.client.RemoteDisconnected)):
                    self.response(host, '/v1/content?path=', identity)
            self.assertEqual(self.response(host, '/v1/content?path='),
                             (200, self.note.read_bytes(), hashlib.sha256(self.note.read_bytes()).hexdigest()))
            for path in ('/v1/files?path=', '/v1/content?path=other', '/v1/clipboard', '/v1/terminal', '/v1/info'):
                self.assertIn(self.response(host, path)[0], (403, 404))
            for method in ('PUT', 'POST', 'DELETE'):
                self.assertEqual(self.response(host, '/v1/content?path=', method=method)[0], 501)
            # The TLS peer remains valid if verifier settings change; the leaf pin is still mandatory.
            host.guest_digest = '0' * 64
            with self.assertRaises((OSError, http.client.RemoteDisconnected)):
                self.response(host, '/v1/content?path=')

    def test_selected_file_replacement_and_expiry_fail_closed(self):
        with self.running(self.note) as host:
            self.note.rename(self.note.with_suffix('.old'))
            self.note.write_bytes(b'Different file')
            self.assertEqual(self.response(host, '/v1/content?path=')[0], 409)
        with self.running(self.note) as host:
            host.deadline = time.monotonic() - 1
            self.assertEqual(self.response(host, '/v1/content?path=')[0], 403)

    def test_folder_metadata_content_and_replacement(self):
        sub = self.library / 'Folder'
        sub.mkdir()
        sparse = sub / 'movie.mkv'
        with sparse.open('wb') as writer:
            writer.truncate(20 * 1024**3)
        (self.library / '.private').write_text('hidden')
        (self.library / 'link').symlink_to(self.base)
        with self.running(self.library) as host:
            with patch.object(files.Digests, 'get', side_effect=AssertionError('Listings must never hash a file')):
                self.assertEqual({v['name'] for v in json.loads(self.response(host, '/v1/files?path=')[1])['entries']},
                                 {'Folder', 'note.txt'})
                entry = json.loads(self.response(host, '/v1/files?path=Folder')[1])['entries'][0]
                self.assertEqual(entry, {'name': 'movie.mkv', 'size': 20 * 1024**3, 'type': 'file'})
            self.assertEqual(self.response(host, '/v1/content?path=note.txt')[1], self.note.read_bytes())
            for hidden in ('link/note.txt', '.private', '../note.txt'):
                self.assertIn(self.response(host, '/v1/content?path=' + hidden)[0], (400, 403, 404))
            renamed = self.library.with_name(self.library.name + '-moved')
            self.library.rename(renamed)
            try:
                self.library.mkdir()
                self.assertEqual(self.response(host, '/v1/files?path=')[0], 409)
            finally:
                self.library.rmdir()
                renamed.rename(self.library)

    def test_revoke_closes_active_tls_connection_and_stops_transfers(self):
        with self.running(self.note) as host, contextlib.closing(self.client(host)) as client:
            client.connect()
            client.send(b'GET /v1/content?path= HTTP/1.0\r\n')
            limit = time.monotonic() + 2
            while not host.connections and time.monotonic() < limit:
                time.sleep(.01)
            self.assertTrue(host.connections)
            host.server_close()
            self.assertTrue(host.digest.closed.is_set())
            with contextlib.suppress(ConnectionResetError, ssl.SSLEOFError):
                self.assertEqual(client.sock.recv(1), b'')

    def test_active_download_is_cut_off_on_revocation(self):
        payload = b'x' * (4 * files.CHUNK)
        self.note.write_bytes(payload)
        paused, proceed = threading.Event(), threading.Event()
        original_pread = os.pread

        def paused_read(fd, size, offset):
            if offset == files.CHUNK:
                paused.set()
                proceed.wait(3)
            return original_pread(fd, size, offset)

        with self.running(self.note) as host, contextlib.closing(self.client(host)) as client:
            host.digest.remember(files.fingerprint(self.note.stat()), hashlib.sha256(payload).hexdigest())
            with patch.object(os, 'pread', paused_read):
                client.request('GET', '/v1/content?path=')
                reply = client.getresponse()
                try:
                    self.assertEqual(reply.read(files.CHUNK), payload[:files.CHUNK])
                    self.assertTrue(paused.wait(3))
                    host.server_close()
                finally:
                    proceed.set()
                with self.assertRaises((http.client.IncompleteRead, ConnectionResetError, ssl.SSLEOFError)):
                    reply.read()
                reply.close()

    def test_denied_owner_approval_never_publishes_or_listens(self):
        card = self.library / 'host-card.json'
        result = subprocess.run([sys.executable, 'orbit.py', 'guest-file', str(self.note),
                                 '--name', 'Test', '--certificate', str(self.tls_dirs['approved'] / 'cert.pem'),
                                 '--fingerprint', self.guest_digest, '--bind', '127.0.0.1',
                                 '--host-card', str(card)], input='SHARE FILES\n', capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('terminal', result.stderr.lower())
        self.assertFalse(card.exists())

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor mount IDs')
    def test_linux_listing_excludes_foreign_mount_on_same_device(self):
        with guest_files.selected_item(self.library) as scope:
            root_mount = scope.root['mount_id']
            def mount_for(fd):
                if os.fstat(fd).st_ino == self.note.stat().st_ino:
                    return root_mount + 1
                return root_mount
            with patch.object(files, 'linux_mount_id', side_effect=mount_for):
                self.assertEqual(scope.listing(''), [])
                with self.assertRaises(files.Problem), scope.open_file('note.txt'):
                    pass
