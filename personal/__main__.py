"""Configure or run the personal device endpoint on this host."""
# SPDX-License-Identifier: GPL-3.0-only
import argparse
import os
from pathlib import Path
import subprocess
import sys
from .state import PORT, Store


def main():
    parser = argparse.ArgumentParser(description='Orbit personal devices')
    parser.add_argument('--state', type=Path, default=Path.home()/'.local/share/orbit-personal',
                        help='private host profile directory')
    cmds = parser.add_subparsers(dest='command', required=True)
    init = cmds.add_parser('init', help='create the local TLS identity')
    init.add_argument('--name', required=True, help='display name for this host')
    folder = cmds.add_parser('folder', help='register a read-only folder')
    folder.add_argument('name'); folder.add_argument('path', type=Path)
    cmds.add_parser('folders', help='list registered folders')
    cmds.add_parser('unfolder', help='withdraw a folder from every device').add_argument('id')
    pair = cmds.add_parser('pair', help='issue a private setup URI for one personal device')
    pair.add_argument('name'); pair.add_argument('--host', required=True, help='address clients will reach')
    pair.add_argument('--port', type=int, default=PORT)
    pair.add_argument('--grant', choices=['files','clipboard'], action='append', required=True)
    pair.add_argument('--root', action='append', help='restrict files grant to this folder ID; repeat as needed')
    cmds.add_parser('devices', help='list paired devices and their grants')
    cmds.add_parser('revoke', help='revoke a personal device token immediately').add_argument('id')
    serve = cmds.add_parser('serve', help='serve on a particular IP address until Ctrl-C')
    serve.add_argument('--bind', default='127.0.0.1', help='specific LAN/VPN interface address')
    serve.add_argument('--port', type=int, default=PORT)
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(args.state)
    if args.command == 'init':
        store.initialize(args.name)
        print(f'Personal host profile ready in {store.path}')
    elif args.command == 'folder':
        print(store.folder(args.name, args.path))
    elif args.command == 'pair':
        print(store.pair(args.name, args.host, args.port, args.grant, args.root))
    elif args.command in ('devices','folders'):
        kind = 'devices' if args.command == 'devices' else 'roots'
        for key, item in store.load()[kind].items():
            status = ', '.join(item['grants']) if kind == 'devices' else item['path']
            print(f"{key}  {item['name']}  {status}")
    elif args.command in ('revoke','unfolder'):
        store.remove('devices' if args.command == 'revoke' else 'roots', args.id)
        print('Device revoked.' if args.command == 'revoke' else 'Folder withdrawn.')
    else:
        from .server import PersonalServer
        if not 1 <= args.port <= 65535:
            raise ValueError('Choose a valid TCP port.')
        with PersonalServer(args.bind, args.port, store) as server:
            print(f'Personal device endpoint on {args.bind} port {args.port}. Press Ctrl-C to stop.', flush=True)
            server.serve_forever()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Orbit Personal: {error}')
