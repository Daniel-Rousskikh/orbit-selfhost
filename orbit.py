#!/usr/bin/env python3
"""Orbit local host setup. Requires Python 3.9 or newer."""
# SPDX-License-Identifier: GPL-3.0-only
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from scripts import host_install

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description='Orbit • self-hosted streaming and workspace tools')
    commands = parser.add_subparsers(dest='command', required=True)
    install = commands.add_parser('install-host', help='verify and install the upstream Sunshine host package')
    install.add_argument('--dest', type=Path, default=ROOT / '.orbit-install', help='install directory')
    host = commands.add_parser('host', help='run your personal Sunshine host in the foreground')
    host.add_argument('--sunshine', type=Path, help='installed executable or macOS .app')
    host.add_argument('--state', type=Path, default=Path.home() / '.local/share/orbit-host',
                      help='private directory for your host’s device pairings')
    if os.name == 'posix' and sys.platform in ('linux', 'darwin'):
        from scripts import guest_files, guest_session
        guest_session.add_arguments(commands)
        guest_files.add_arguments(commands)
    ws = commands.add_parser('workspace', add_help=False, help='run the local workspace CLI')
    ws.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command == 'install-host':
        path = host_install.install(args.dest)
        print(f'Verified Sunshine package at {path}')
        if sys.platform == 'win32':
            print('Open this MSI to review and perform the Windows installation.')
        else:
            print('Hosting starts when you run the host command.')
    elif args.command == 'guest':
        return guest_session.run_guest(args)
    elif args.command == 'guest-file':
        return guest_files.run(args)
    elif args.command == 'workspace':
        node = shutil.which('node')
        if not node:
            parser.error('Install Node.js 22.13 or newer to run Workspace.')
        return subprocess.call([node, ROOT / 'clients/workspace/start.mjs', *(args.arguments or ['help'])])
    else:
        if os.name != 'posix' or sys.platform not in ('linux', 'darwin'):
            parser.error('Use the Sunshine service and pairing UI on Windows.')
        from scripts.host_session import run_host
        return run_host(args)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'Orbit: {error}')
