"""Regression checks for explicit, isolated guest desktop approval on macOS and Linux."""
# SPDX-License-Identifier: GPL-3.0-only
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if os.name == 'posix':
    from scripts import guest_session as guest


ROOT = Path(__file__).resolve().parents[1]


class Terminal(io.StringIO):
    def isatty(self):
        return True


@unittest.skipUnless(os.name == 'posix' and shutil.which('openssl'), 'POSIX host with openssl')
class GuestApproval(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cert = self.root / 'client.crt'
        self.key = self.root / 'client.key'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=Guest test', '-out', self.cert, '-keyout', self.key],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        self.pem = self.cert.read_text()
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(self.pem)).hexdigest()
        self.args = SimpleNamespace(name='Guest fixture', certificate=self.cert, fingerprint=self.fingerprint,
                                    bind='127.0.0.1', port=57989, minutes=10, sunshine=None,
                                    host_card=self.root / 'card.json')

    def test_guest_requires_one_verified_public_certificate(self):
        self.assertEqual(guest.read_certificate(self.cert, self.fingerprint.upper()), self.pem)
        wrong = hashlib.sha256(b'another certificate').hexdigest()
        with self.assertRaises(ValueError):
            guest.read_certificate(self.cert, wrong)
        for contents in (self.key.read_text(), self.pem + self.pem, self.pem + self.key.read_text()):
            self.cert.write_text(contents)
            with self.assertRaises(ValueError):
                guest.read_certificate(self.cert, self.fingerprint)

    def test_decline_and_pipes_never_prepare_publish_or_start(self):
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        with patch.object(Path, 'home', return_value=self.root), patch.object(guest, 'verified_engine'), \
             patch.object(guest, 'prepare_guest') as prepare, patch.object(guest.host_session, 'supervise') as start:
            for source, output in [(Terminal('\n'), Terminal()), (Terminal('yes\n'), Terminal()),
                                   (io.StringIO('SHARE\n'), Terminal()), (Terminal('SHARE\n'), io.StringIO())]:
                with patch('sys.stdin', source), patch('sys.stdout', output), self.assertRaises(ValueError):
                    guest.run_guest(self.args)
                if source.isatty() and output.isatty():
                    warning = output.getvalue()
                    for phrase in ('Guest fixture', self.fingerprint, '10 minute', 'record', 'Ctrl-C', 'SHARE'):
                        self.assertIn(phrase, warning)
            prepare.assert_not_called()
            start.assert_not_called()
            self.assertFalse(self.args.host_card.exists())

    def test_invalid_scope_and_existing_host_card_fail_before_consent(self):
        with patch.object(guest, 'verified_engine') as engine, patch.object(guest, 'confirm_guest') as confirm:
            for attrs in (dict(minutes=0), dict(minutes=61), dict(bind='0.0.0.0'), dict(bind='8.8.8.8'),
                          dict(port=65535), dict(name='Guest\nAnother line')):
                args = SimpleNamespace(**{**vars(self.args), **attrs})
                with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                    guest.run_guest(args)
            self.args.host_card.write_text('existing')
            with self.assertRaises(ValueError):
                guest.run_guest(self.args)
            engine.assert_not_called()
            confirm.assert_not_called()
            self.assertEqual(self.args.host_card.read_text(), 'existing')

    def test_profile_contains_only_one_guest_one_desktop_and_no_input_or_audio(self):
        temp = self.root / 'session'
        temp.mkdir(mode=0o700)
        config, card = guest.prepare_guest(temp, self.args.name, self.pem, '127.0.0.1', 57989)
        settings = dict(line.split(' = ', 1) for line in config.read_text().splitlines())
        for key in ('mouse', 'keyboard', 'controller', 'native_pen_touch', 'stream_audio', 'upnp'):
            self.assertEqual(settings[key], 'disabled', key)
        for key in ('lan_encryption_mode', 'wan_encryption_mode'):
            self.assertEqual(settings[key], '2', key)
        self.assertEqual(settings['origin_web_ui_allowed'], 'pc')
        self.assertEqual(settings['bind_address'], '127.0.0.1')
        self.assertEqual(json.loads(Path(settings['file_apps']).read_text()), {'env': {}, 'apps': [{'name': 'Desktop'}]})
        state = json.loads(Path(settings['file_state']).read_text())['root']
        self.assertNotIn('devices', state)
        self.assertEqual(len(state['named_devices']), 1)
        device = state['named_devices'][0]
        self.assertEqual((device['name'], device['cert'], device['enabled']), (self.args.name, self.pem, True))
        self.assertEqual(card['kind'], 'desktop')
        self.assertEqual(card['uuid'], state['uniqueid'])
        self.assertNotIn('PRIVATE KEY', json.dumps(card))
        self.assertEqual(card['certificate'], Path(settings['cert']).read_text())
        self.assertNotEqual(card['certificate'], self.pem)
        guest.publish_card(self.args.host_card, card)
        with self.assertRaises(FileExistsError):
            guest.publish_card(self.args.host_card, {})
        self.assertEqual(json.loads(self.args.host_card.read_text()), card)
        with self.assertRaises(ValueError):
            guest.prepare_guest(temp, self.args.name, self.pem, '127.0.0.1', 57989)


    def test_receiver_rejects_cross_scope_and_wrong_host_before_launching(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, card = guest.prepare_guest(root, self.args.name, self.pem, '127.0.0.1', 57989)
            guest.publish_card(self.args.host_card, card)
        fake_viewer = self.root / 'viewer'
        started = self.root / 'viewer-started'
        fake_viewer.write_text('#!/bin/sh\ntouch "$ORBIT_TEST_VIEWER_MARKER"\n')
        fake_viewer.chmod(0o700)
        state = self.root / 'uninitialized-state'
        client = [sys.executable, str(ROOT / 'scripts/guest_client.py')]
        host_pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(card['certificate'])).hexdigest()
        for command, pin, extra in [('files', host_pin, []), ('view', self.fingerprint, ['--orbit', str(fake_viewer)])]:
            with self.subTest(command=command):
                result = subprocess.run([*client, command, str(self.args.host_card), '--fingerprint', pin,
                                         '--state', str(state), *extra], cwd=ROOT, capture_output=True,
                                        env={**os.environ, 'ORBIT_TEST_VIEWER_MARKER': str(started)})
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(started.exists())
                self.assertFalse(state.exists(), 'An invalid invitation should fail before opening the private identity')


@unittest.skipUnless(os.name == 'posix', 'POSIX guest watchdog')
class GuestLifetime(unittest.TestCase):
    def test_expiry_and_launcher_loss_stop_listener_and_erase_private_state(self):
        listener = """import os, socket, sys, time
from pathlib import Path
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    sock.listen()
    Path('active').write_text(f'{os.getpid()} {sock.getsockname()[1]}')
    time.sleep(45)
"""
        supervisor = """from scripts import host_session
import sys,time
from pathlib import Path
root=Path(sys.argv[1])
sys.exit(host_session.supervise(sys.executable, root/'test_engine.py', root,
                               deadline=time.monotonic()+float(sys.argv[2]), cleanup_on_loss=root))
"""
        for mode in ('expiry-with-launcher-suspended', 'launcher-exit'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / 'session'
                root.mkdir(mode=0o700)
                (root / 'test_engine.py').write_text(listener)
                child = subprocess.Popen([sys.executable, '-c', supervisor, str(root), '2' if mode.startswith('expiry') else '30'],
                                         cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                engine = None
                try:
                    until = time.monotonic() + 5
                    while time.monotonic() < until and not (root / 'active').exists():
                        time.sleep(.02)
                    engine, port = map(int, (root / 'active').read_text().split())
                    with socket.create_connection(('127.0.0.1', port), .25):
                        pass
                    if mode.startswith('expiry'):
                        os.kill(child.pid, signal.SIGSTOP)
                    else:
                        child.kill()
                    until = time.monotonic() + 6
                    while root.exists() and time.monotonic() < until:
                        time.sleep(.03)
                    self.assertFalse(root.exists(), 'Watchdog must erase ephemeral identity material')
                    with self.assertRaises(OSError):
                        socket.create_connection(('127.0.0.1', port), .25)
                finally:
                    if child.poll() is None:
                        os.kill(child.pid, signal.SIGCONT)
                        child.terminate()
                    try:
                        child.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    if engine is not None and root.exists():
                        with contextlib.suppress(ProcessLookupError, PermissionError):
                            os.killpg(engine, signal.SIGKILL)


if __name__ == '__main__':
    unittest.main()
