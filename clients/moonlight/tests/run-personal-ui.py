#!/usr/bin/env python3
"""Run the production desktop personal view against a disposable TLS endpoint."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser()
parser.add_argument('test_binary', type=Path)
args = parser.parse_args()
with tempfile.TemporaryDirectory(prefix='orbit-personal-ui-') as folder:
    root = Path(folder)
    profile = root / 'client'
    profile.mkdir(mode=0o700)
    files = root / 'files'
    files.mkdir(mode=0o700)
    (files / 'note.txt').write_bytes(b'verified personal test\n')
    with (files / 'batch.bin').open('wb') as test_data:
        test_data.truncate(33 * 1024**2)
    with (files / 'large-video.mkv').open('wb') as sparse:
        sparse.truncate(20 * 1024**3)
    cli = [sys.executable, '-m', 'personal', '--state', str(root/'host')]
    def run(*arguments):
        return subprocess.check_output([*cli, *arguments], cwd=ROOT, text=True).strip()
    run('init', '--name', 'Test host')
    root_id = run('folder', 'Approved files', str(files))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = str(sock.getsockname()[1])
    setup = run('pair','Test desktop','--host','127.0.0.1','--port',port,'--grant','clipboard','--grant','files','--root',root_id)
    server = subprocess.Popen([*cli,'serve','--port',port],cwd=ROOT,stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if server.poll() is not None: raise RuntimeError('Test endpoint exited.')
            try:
                with socket.create_connection(('127.0.0.1',int(port)),timeout=.1): break
            except OSError: time.sleep(.05)
        env = {**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software','ORBIT_PROFILE_DIR':str(profile),'QT_QUICK_CONTROLS_STYLE':'Material',
               'ORBIT_UI_TEST_STATE':str(root/'host'),'ORBIT_UI_TEST_SOURCE':str(ROOT),'ORBIT_UI_TEST_PYTHON':sys.executable}
        subprocess.run([args.test_binary.resolve(), ROOT/'clients/moonlight/personal/PersonalView.qml',root/'saved.txt'],
                       env=env,input=setup+'\n',text=True,check=True,timeout=70)
    finally:
        server.terminate(); server.wait(timeout=12)
