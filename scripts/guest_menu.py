#!/usr/bin/env python3
"""Interactive entry point for the same scoped guest commands documented in GUESTS.md."""
# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import os
import shlex
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]


def ask(label, default=None):
    suffix = f' [{default}]' if default else ''
    try:
        value = input(label + suffix + ': ').strip()
    except EOFError:
        raise KeyboardInterrupt from None
    if not value and default is None:
        raise ValueError('No value supplied. Cancelled.')
    return value or default


def local_path(label, default=None):
    value = str(ask(label, default))
    # Finder and shell drag-and-drop commonly quote a path or escape its spaces.
    if not Path(value).expanduser().exists() and (value[:1] in ("'", '"') or '\\ ' in value):
        parts = shlex.split(value)
        if len(parts) == 1:
            value = parts[0]
    return str(Path(value).expanduser().absolute())


def run():
    if sys.platform not in ('darwin', 'linux') or not sys.stdin.isatty():
        raise ValueError('Open Guest Sharing in a terminal on macOS or Linux.')
    print('Orbit Guest Sharing\n\nHost\n  1  Share my desktop for viewing\n  2  Share one file or folder for reading'
          '\n\nGuest\n  3  Export my guest device certificate\n  4  View an approved desktop'
          '\n  5  Browse or download an approved item\n\n  0  Exit')
    choice = ask('Choose an action', '0')
    client = [sys.executable, str(ROOT/'scripts/guest_client.py')]
    if choice == '0':
        return 0
    if choice == '3':
        cmd = client + ['identity', '--out', local_path('Save your PUBLIC certificate to a new file')]
    elif choice in ('4', '5'):
        card = local_path('Invitation file from the host')
        pin = ask('Host SHA-256 confirmed through a separate trusted channel')
        if choice == '4':
            cmd = client + ['view', card, '--fingerprint', pin]
            if not (ROOT.parent/'On this Mac/Orbit.app').is_dir():
                cmd += ['--orbit', local_path('Your Orbit desktop executable or .app')]
        else:
            cmd = client + ['files', card, '--fingerprint', pin]
            action = ask('List a directory (1) or download a file (2)', '1')
            if action not in ('1', '2'):
                raise ValueError('Unknown file action.')
            relative = ask('Relative item path (Enter for the shared item itself)', '')
            if relative:
                cmd += ['--path', relative]
            if action == '2':
                cmd += ['--save', local_path('Save to a new local file')]
    elif choice in ('1', '2'):
        cmd = [sys.executable, str(ROOT/'orbit.py'), 'guest' if choice == '1' else 'guest-file']
        if choice == '2':
            cmd.append(local_path('File or folder to share'))
        cmd += ['--name', ask('Guest name'), '--certificate', local_path("Guest's public certificate"),
                '--fingerprint', ask("Guest device SHA-256 confirmed through a separate trusted channel"),
                '--minutes', ask('Maximum duration in minutes (1–60)', '10'),
                '--bind', ask('This host’s LAN or private VPN IPv4 address')]
        download_dir = Path.home()/'Downloads'
        if not download_dir.is_dir():
            download_dir = Path.cwd()
        name = 'orbit-guest-' + uuid.uuid4().hex[:10] + '.json'
        cmd += ['--host-card', local_path('Create the invitation at', str(download_dir/name))]
        local_sunshine = ROOT.parent/'On this Mac/Sunshine.app'
        if choice == '1' and local_sunshine.is_dir():
            cmd += ['--sunshine', str(local_sunshine)]
    else:
        raise ValueError('Unknown action.')
    # The host command performs its own scope confirmation before opening a listener.
    os.execv(sys.executable, cmd)


if __name__ == '__main__':
    try:
        sys.exit(run())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError) as error:
        sys.exit(f'Orbit guest: {error}')
