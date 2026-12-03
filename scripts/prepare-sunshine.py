#!/usr/bin/env python3
"""Apply Orbit's experimental Linux host patches to a pinned Sunshine checkout."""
# SPDX-License-Identifier: GPL-3.0-only
import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REVISION = '7c8926d7019d99881986fb53fb4bba7d98daa606'
PATCHES = ('sunshine-x11-headless', 'sunshine-local-build', 'sunshine-local-presence',
           'sunshine-orbit-pipewire', 'sunshine-negotiated-transport')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'external/Sunshine')
    git = ['git', '-C', str(parser.parse_args().source.resolve())]
    if subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip() != REVISION:
        raise SystemExit('Fetch the pinned Sunshine source before applying the host changes.')
    patches = [str(ROOT / 'platform/linux/patches' / (name + '.patch')) for name in PATCHES]
    if subprocess.run([*git, 'apply', '--reverse', '--check', *patches], capture_output=True).returncode:
        subprocess.run([*git, 'apply', '--check', *patches], check=True)
        subprocess.run([*git, 'apply', *patches], check=True)
    print('Orbit Linux host patches are ready.')
