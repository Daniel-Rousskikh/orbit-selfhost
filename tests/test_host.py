"""Offline tests for pinned packages and the local host lifecycle."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import ssl
import threading
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import host_install
if os.name == 'posix':
    from scripts import host_session


class Packages(unittest.TestCase):
    def test_corrupt_or_incomplete_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'package'
            entry = {'bytes': 4, 'sha256': hashlib.sha256(b'test').hexdigest()}
            p.write_bytes(b'test')
            host_install.verify_file(p, entry)
            for invalid in (b'tes', b'text'):
                p.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    host_install.verify_file(p, entry)

    def test_all_supported_packages_have_hashes(self):
        for platform_name, arch in [('darwin', 'arm64'), ('linux', 'aarch64'), ('win32', 'AMD64'),
                                    ('darwin', 'x86_64'), ('linux', 'x86_64'), ('win32', 'ARM64')]:
            with patch.object(sys, 'platform', platform_name), patch('platform.machine', return_value=arch):
                self.assertRegex(host_install.artifact()['sha256'], r'^[0-9a-f]{64}$')


@unittest.skipUnless(os.name == 'posix', 'POSIX host runner')
class Sessions(unittest.TestCase):
    def test_private_host_defaults_and_password_storage(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            password = 'temporary-test-password'
            cfg = host_session.prepare(root, False, lambda _: password)
            content = cfg.read_text()
            for setting in ('origin_web_ui_allowed = pc', 'upnp = disabled', 'lan_encryption_mode = 2',
                            'wan_encryption_mode = 2', 'port = 47989'):
                self.assertIn(setting, content)
            self.assertNotIn(password, (root / 'admin.json').read_text())
            self.assertEqual((root / 'admin.json').stat().st_mode & 0o777, 0o600)
            cfg.write_text(content + 'encoder = videotoolbox\n')
            host_session.prepare(root, False, lambda _: self.fail('Repeated password request'))
            self.assertIn('encoder = videotoolbox', cfg.read_text())

    def test_existing_unrelated_directory_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'apps.json').write_text('existing')
            with self.assertRaises(ValueError):
                host_session.prepare(root, False, lambda _: self.fail('Password requested'))
            self.assertEqual((root / 'apps.json').read_text(), 'existing')
            root.chmod(0o755)
            with self.assertRaises(ValueError):
                host_session.private_directory(root)

    def test_managed_install_is_reverified_and_custom_engine_is_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            local = root / '.orbit-install'
            local.mkdir(mode=0o700)
            engine = local / 'test.AppImage'
            engine.write_bytes(b'candidate')
            engine.chmod(0o700)
            entry = {'file':engine.name, 'bytes':9, 'sha256':hashlib.sha256(b'candidate').hexdigest()}
            with patch.object(host_install, 'ROOT', root), patch.object(host_install, 'artifact', return_value=entry), patch.object(sys, 'platform', 'linux'):
                self.assertEqual(host_session.resolve_engine(None), engine.resolve())
                engine.write_bytes(b'altered!!')
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    host_session.resolve_engine(None)
                (local / engine.name).unlink()
                with self.assertRaises(ValueError):
                    host_session.resolve_engine(None)
                self.assertEqual(host_session.resolve_engine(Path(sys.executable)), Path(sys.executable).resolve())

    def test_same_guest_lock_cannot_be_taken_twice(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with host_session.session_lock(root, 'guest.lock'):
                with self.assertRaisesRegex(ValueError, 'Another Orbit session'):
                    with host_session.session_lock(root, 'guest.lock'):
                        self.fail('second share acquired owner lock')
            with host_session.session_lock(root, 'guest.lock'):
                self.assertEqual((root / 'guest.lock').stat().st_mode & 0o777, 0o600)

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL is needed to generate disposable test certificates')
    def test_local_readiness_requires_our_profile_certificate_and_actual_port(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            extensions = root / 'test.cnf'
            extensions.write_text('[req]\ndistinguished_name=subject\nx509_extensions=ext\n[subject]\n[ext]\n'
                                  'basicConstraints=critical,CA:true\nkeyUsage=critical,digitalSignature,keyCertSign,keyEncipherment\n'
                                  'subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n')
            for n in ('profile','other'):
                subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',str(extensions),
                                '-subj','/CN=localhost','-keyout',str(root / (n + '.key')),'-out',str(root / (n + '.pem'))],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(root / 'profile.pem', root / 'profile.key')
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',0)); listener.listen(); listener.settimeout(4)
                def serve():
                    for _ in range(2):
                        peer, _ = listener.accept()
                        with peer, contextlib.suppress(ssl.SSLError), context.wrap_socket(peer, server_side=True):
                            pass
                thread = threading.Thread(target=serve,daemon=True); thread.start()
                port = listener.getsockname()[1]-1
                config = root / 'sunshine.conf'
                for name, result in [('other',False), ('profile',True)]:
                    config.write_text(f'port = {port}\ncert = {root / (name + ".pem")}\n')
                    endpoint = host_session.admin_endpoint(config,root)
                    self.assertEqual(endpoint[1],port)
                    self.assertEqual(host_session.is_ready(endpoint),result)
                thread.join(5)
                self.assertFalse(thread.is_alive())

    def test_guest_expiry_and_controller_loss_stop_host(self):
        # Test a loopback listener in a descendant of the engine, so killing only
        # the wrapper fails this test. The target fixtures have no desktop access.
        for reason in ('owner-closed','expired','watchdog-lost','launcher-lost'):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                listener = ('import socket,time; from pathlib import Path; s=socket.socket(); '
                            's.bind(("127.0.0.1",0)); s.listen(); Path("port").write_text(str(s.getsockname()[1])); time.sleep(30)')
                (root / 'host.py').write_text('import os,subprocess,sys,time\nfrom pathlib import Path\n'
                    'Path("engine.pid").write_text(str(os.getpid()))\n'
                    f'subprocess.Popen([sys.executable,"-c",{listener!r}])\ntime.sleep(30)\n')
                harness = """from scripts import host_session as h
import os, sys
from pathlib import Path
root = Path(sys.argv[1]); real_fork = os.fork
def record():
    pid = real_fork()
    if pid: (root/'watchdog.pid').write_text(str(pid))
    return pid
h.os.fork = record
sys.exit(h.supervise(sys.executable, root/'host.py', root, 0, float(sys.argv[2]), guest=True))
"""
                child = subprocess.Popen([sys.executable, '-c', harness, td, '1' if reason == 'expired' else '20'],
                                         stdin=subprocess.PIPE,stderr=subprocess.PIPE)
                engine_pid = None
                try:
                    until = time.monotonic() + 5
                    while not (root / 'port').exists() and time.monotonic() < until:
                        time.sleep(.03)
                    engine_pid = int((root / 'engine.pid').read_text())
                    address = ('127.0.0.1', int((root / 'port').read_text()))
                    with socket.create_connection(address,.5):
                        pass
                    if reason == 'owner-closed':
                        child.stdin.close()
                    elif reason == 'watchdog-lost':
                        os.kill(int((root / 'watchdog.pid').read_text()),signal.SIGKILL)
                    elif reason == 'launcher-lost':
                        child.kill()
                    status = child.wait(timeout=5)
                    if reason in ('owner-closed','expired'):
                        self.assertEqual(status,0, child.stderr.read())
                    else:
                        self.assertNotEqual(status,0)
                    until = time.monotonic()+4
                    while time.monotonic()<until:
                        try:
                            with socket.create_connection(address,.15): pass
                        except OSError:
                            break
                        time.sleep(.05)
                    with self.assertRaises(OSError):
                        socket.create_connection(address,.2)
                    if reason == 'launcher-lost':
                        while root.exists() and time.monotonic()<until: time.sleep(.05)
                        self.assertFalse(root.exists(), 'watchdog should remove orphaned guest credentials')
                finally:
                    child.stdin.close(); child.stderr.close()
                    if child.poll() is None: child.kill(); child.wait(timeout=3)
                    if engine_pid:
                        with contextlib.suppress(ProcessLookupError,PermissionError): os.killpg(engine_pid,signal.SIGKILL)


if __name__ == '__main__':
    unittest.main()
