"""Offline regression tests for retrying a verified installation."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import host_install


@unittest.skipUnless(os.name == 'posix', 'POSIX AppImage permissions')
class InstallRelease(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = b'fixture package'
        self.dest = Path(self.temp.name)
        self.file = self.dest / 'fixture.AppImage'
        self.entry = {'file': self.file.name, 'bytes': len(self.data),
                      'sha256': hashlib.sha256(self.data).hexdigest()}
        self.addCleanup(patch.stopall)
        patch.object(host_install, 'artifact', return_value=self.entry).start()
        patch.object(sys, 'platform', 'linux').start()

    def test_verified_existing_package_without_execute_permission(self):
        self.file.write_bytes(self.data)
        self.file.chmod(0o600)
        self.assertEqual(host_install.install(self.dest), self.file)
        self.assertTrue(os.access(self.file, os.X_OK))

    def test_shared_writable_existing_package_refused(self):
        self.file.write_bytes(self.data)
        self.file.chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'other users'):
            host_install.install(self.dest)

    def test_concurrent_destination_verified_and_never_overwritten(self):
        def concurrent_download(path, entry):
            path.write_bytes(self.data)
            self.file.write_bytes(winner)
            self.file.chmod(0o700)

        with patch.object(host_install, 'download', side_effect=concurrent_download):
            winner = self.data
            self.assertEqual(host_install.install(self.dest), self.file)
            self.file.unlink()
            winner = b'other'
            with self.assertRaises(ValueError):
                host_install.install(self.dest)
            self.assertEqual(self.file.read_bytes(), winner)



@unittest.skipUnless(sys.platform == 'darwin', 'macOS atomic bundle installation')
class MacPublication(unittest.TestCase):
    def test_complete_bundle_does_not_replace_an_existing_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            stage, destination = (Path(temp) / name for name in ('candidate.app', 'Sunshine.app'))
            stage.mkdir()
            destination.mkdir()
            content = stage / 'Contents'
            content.mkdir()
            with self.assertRaises(FileExistsError):
                host_install.publish_mac_app(stage, destination)
            self.assertTrue(content.is_dir())
            self.assertEqual(list(destination.iterdir()), [])
            destination.rmdir()
            host_install.publish_mac_app(stage, destination)
            self.assertTrue((destination / 'Contents').is_dir())
