"""The descriptor-relative read side of Orbit's scoped transfer protocol."""
# SPDX-License-Identifier: GPL-3.0-only
from collections import OrderedDict
import contextlib
import hashlib
import os
from pathlib import Path
import stat
import threading
import time

from clients.workspace.files import CHUNK, MAX_SIZE, open_approved_root

ASYNC_THRESHOLD = 32 * CHUNK
MAX_ENTRIES = 4000


class Problem(Exception):
    def __init__(self, code, message, headers=None):
        super().__init__(message)
        self.code = code
        self.headers = headers or {}


def valid_name(name):
    return (isinstance(name, str) and name and not name.startswith('.') and
            name.isprintable() and not any(c in name for c in '/\\') and len(name.encode('utf8')) <= 255)


def components(relative):
    if len(relative) > 4096:
        raise Problem(400, 'Path is too long.')
    if not relative:
        return []
    parts = relative.split('/')
    if len(parts) > 128 or not all(valid_name(part) for part in parts):
        raise Problem(400, 'Use a visible relative path within the approved folder.')
    return parts


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def readable_file(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_SIZE


def linux_mount_id(fd):
    """Read the mount of this open descriptor, including same-device bind mounts."""
    try:
        lines = Path(f'/proc/self/fdinfo/{fd}').read_text('ascii').splitlines()
        return next(int(line.split()[1]) for line in lines if line.startswith('mnt_id:'))
    except (OSError, StopIteration, ValueError, IndexError) as error:
        raise Problem(403, 'Cannot verify the Linux mount of the approved item.') from error


def same_mount(root, fd):
    return 'mount_id' not in root or root['mount_id'] == linux_mount_id(fd)


@contextlib.contextmanager
def directory(root, parts):
    # Start at '/', never follow links, and recheck the approved directory's original
    # filesystem identity. Open descriptors keep subsequent lookups scoped to that tree.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    expected = {'dev': str(root['dev']), 'ino': str(root['ino'])}
    try:
        fd = open_approved_root(root['path'], expected)
    except ValueError as error:
        raise Problem(409, 'The approved folder changed. Approve it again on the host.') from error
    try:
        if not same_mount(root, fd):
            raise Problem(409, 'The approved folder mount changed.')
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if os.fstat(fd).st_dev != root['dev'] or not same_mount(root, fd):
                raise Problem(403, 'Mounted folders require their own approval.')
        yield fd
    finally:
        os.close(fd)


def listing(root, path):
    entries = []
    with directory(root, components(path)) as fd, os.scandir(fd) as items:
        for item in items:
            if not valid_name(item.name):
                continue
            try:
                if 'mount_id' in root:
                    # O_PATH obtains metadata without opening a file for reading.
                    entry_fd = os.open(item.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        if not same_mount(root, entry_fd):
                            continue
                        info = os.fstat(entry_fd)
                    finally:
                        os.close(entry_fd)
                else:
                    info = item.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            is_dir = stat.S_ISDIR(info.st_mode)
            if info.st_dev != root['dev'] or not (is_dir or readable_file(info)):
                continue
            if len(entries) == MAX_ENTRIES:
                raise Problem(413, 'This folder has more than 4000 entries. Approve a smaller subfolder.')
            entries.append({'name': item.name, 'type': 'directory' if is_dir else 'file',
                            'size': None if is_dir else info.st_size})
    return sorted(entries, key=lambda e: (e['type'] != 'directory', e['name'].casefold(), e['name']))


@contextlib.contextmanager
def open_file(root, path):
    parts = components(path)
    if not parts:
        raise Problem(400, 'Select a file.')
    with directory(root, parts[:-1]) as d:
        before = os.stat(parts[-1], dir_fd=d, follow_symlinks=False)
        if not readable_file(before) or before.st_dev != root['dev']:
            raise Problem(403, 'Select a regular file in this folder.')
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
        try:
            info = os.fstat(fd)
            if not same_mount(root, fd):
                raise Problem(403, 'Mounted files require their own approval.')
            if not readable_file(info) or fingerprint(info) != fingerprint(before):
                raise Problem(409, 'The selected file changed.')
            yield fd, info
        finally:
            os.close(fd)


class Digests:
    """Hash only selected files; at most two outstanding large reads per host."""
    def __init__(self, threshold=ASYNC_THRESHOLD):
        self.threshold = threshold
        self.lock = threading.Lock()
        self.completed = OrderedDict()
        self.jobs = {}
        self.failures = OrderedDict()
        self.closed = threading.Event()

    def compute(self, fd, key, allowed, progress):
        digest = hashlib.sha256()
        offset, next_check = 0, 0.0
        while offset < key[2]:
            now = time.monotonic()
            if self.closed.is_set():
                raise Problem(503, 'Host is stopping.')
            if now >= next_check:
                allowed()
                next_check = now + 0.25
            chunk = os.pread(fd, min(CHUNK, key[2] - offset), offset)
            if not chunk:
                raise Problem(409, 'File changed while preparing the download.')
            digest.update(chunk)
            offset += len(chunk)
            if progress:
                with self.lock:
                    progress['processed'] = offset
        if fingerprint(os.fstat(fd)) != key:
            raise Problem(409, 'File changed while preparing the download.')
        return digest.hexdigest()

    def remember(self, key, digest):
        self.completed[key] = digest
        self.completed.move_to_end(key)
        if len(self.completed) > 128:
            self.completed.popitem(last=False)

    def get(self, fd, info, allowed):
        key = fingerprint(info)
        with self.lock:
            if key in self.completed:
                self.completed.move_to_end(key)
                return self.completed[key]
            if key in self.failures:
                retry_at = self.failures[key]
                if time.monotonic() < retry_at:
                    raise Problem(409, 'Could not finish hashing this file. Check it on the host, then retry.')
                del self.failures[key]
            if key in self.jobs:
                return dict(self.jobs[key])
            if info.st_size > self.threshold:
                if len(self.jobs) >= 2:
                    raise Problem(429, 'Two downloads are being prepared. Try again shortly.', {'Retry-After': '1'})
                progress = {'status': 'preparing', 'processed': 0, 'size': info.st_size}
                worker_fd = os.dup(fd)
                self.jobs[key] = progress
                def work():
                    try:
                        digest = self.compute(worker_fd, key, allowed, progress)
                        with self.lock:
                            self.remember(key, digest)
                    except (OSError, Problem) as error:
                        # Revoking a device cancels its work. Another authorized device may retry.
                        if not isinstance(error, Problem) or error.code not in (401, 403):
                            with self.lock:
                                self.failures[key] = time.monotonic() + 5
                                if len(self.failures) > 128:
                                    self.failures.popitem(last=False)
                    finally:
                        os.close(worker_fd)
                        with self.lock:
                            self.jobs.pop(key, None)
                threading.Thread(target=work, daemon=True).start()
                return dict(progress)
        digest = self.compute(fd, key, allowed, None)
        with self.lock:
            self.remember(key, digest)
        return digest
