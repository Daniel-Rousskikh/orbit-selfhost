"""Regression checks for saving a guest download after verifying a complete response."""
# SPDX-License-Identifier: GPL-3.0-only
from contextlib import nullcontext
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if sys.platform in ('darwin', 'linux'):
    from scripts import guest_client


class FileResponse(io.BytesIO):
    status = 200

    def __init__(self, received, expected):
        super().__init__(received)
        self.headers = {'Content-Length': str(len(expected)), 'X-Orbit-SHA256': hashlib.sha256(expected).hexdigest()}

    def getheader(self, name, default):
        return self.headers.get(name, default)


@unittest.skipUnless(sys.platform in ('darwin', 'linux'), 'guest tools require macOS or Linux')
class GuestDownload(unittest.TestCase):
    def test_incomplete_or_changed_content_leaves_no_output(self):
        expected = b'approved file'
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'received'
            for content in (expected[:-1], b'altered bytes'):
                with self.subTest(content=content), patch.object(
                        guest_client, 'response', return_value=nullcontext(FileResponse(content, expected))):
                    with self.assertRaises(ValueError):
                        guest_client.save({}, None, '', output)
                    self.assertEqual(list(output.parent.iterdir()), [])

    def test_existing_destination_is_preserved_before_any_request(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'existing'
            output.write_bytes(b'my file')
            with patch.object(guest_client, 'response') as send:
                with self.assertRaises(ValueError):
                    guest_client.save({}, None, '', output)
            send.assert_not_called()
            self.assertEqual(output.read_bytes(), b'my file')
