# -*- coding: utf-8 -*-
"""Local, data-only Maya Connect queue (Python 2.7 and Python 3 stdlib).

Receivers heartbeat at least every 10 seconds; leases expire at 30 seconds.
Routes are UUIDs belonging to one Receiver lifetime, never Maya process IDs.
Only job.json publishes a completed asset. receipt.json acknowledges it without
removing either the asset or job. There is deliberately no executable payload,
network listener, automatic scene reading, or automatic asset garbage collection.
A route holds at most MAX_JOBS retained jobs; restart the receiver to get a new
route or explicitly archive old queue data outside this module.

The default root inherits the current user's LOCALAPPDATA ACL. Existing queue
objects must be user-owned, regular, single-link files / real directories. All
path components are checked for symlinks and Windows reparse points, including
on Python 2 where stat does not expose Windows file attributes. This is a local
same-user mailbox, not a security boundary against a malicious process already
running as that user and racing filesystem operations.
"""
from __future__ import unicode_literals

import ctypes
import errno
import json
import math
import os
import re
import stat
import sys
import time
import uuid

try:
    text_type = unicode
    string_types = (basestring,)
    number_types = (int, long, float)
    integer_types = (int, long)
except NameError:
    text_type = str
    string_types = (str,)
    number_types = (int, float)
    integer_types = (int,)

LEASE_SECONDS = 30.0
MAX_JSON_BYTES = 16384
MAX_FBX_BYTES = 2 * 1024 * 1024 * 1024
MAX_JOBS = 256
MAX_RECEIVERS = 128
MAX_TEXT = 256
CHUNK_BYTES = 1024 * 1024
VERSION = 1
_ID = re.compile(r'^[0-9a-f]{32}\Z')


class QueueError(ValueError):
    """Invalid, unsafe, unavailable, or full local queue."""


class PublishCancelled(QueueError):
    """Copy cancelled before the atomic job commit; no job was published."""


def _cancel_check(cancelled):
    if cancelled is not None and cancelled():
        raise PublishCancelled('Sending cancelled before publication')


def _text(value):
    if not isinstance(value, string_types):
        # pathlib objects are accepted by the Python 3 desktop only.
        if hasattr(value, '__fspath__'):
            value = value.__fspath__()
        else:
            raise QueueError('Expected a text value')
    if not isinstance(value, text_type):
        value = value.decode('utf-8')
    if '\x00' in value:
        raise QueueError('NUL in text')
    return value


def _identifier(value):
    value = _text(value)
    if not _ID.match(value):
        raise QueueError('Invalid queue identifier')
    return value


def _label(value):
    value = _text(value)
    if not value.strip() or len(value) > MAX_TEXT or any(ord(c) < 32 for c in value):
        raise QueueError('Invalid label (1-256 printable characters required)')
    return value


def _scene(value):
    # Advertise a display name, never read a scene or retain its absolute path.
    value = _text(value).replace('\\', '/').rsplit('/', 1)[-1]
    if len(value) > MAX_TEXT or any(ord(c) < 32 for c in value):
        raise QueueError('Invalid scene label')
    return value


def _finite(value, low, high):
    if isinstance(value, bool) or not isinstance(value, number_types):
        raise QueueError('Expected a finite number')
    try:
        value = float(value)
    except (ValueError, OverflowError):
        raise QueueError('Expected a finite number')
    if math.isnan(value) or math.isinf(value) or not low <= value <= high:
        raise QueueError('Number outside allowed range')
    return value


def _fps(value):
    return _finite(value, 0.001, 1000.0)


def _version(value):
    return not isinstance(value, bool) and isinstance(value, integer_types) and value == VERSION


def _win_attributes(path):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    call = kernel.GetFileAttributesW
    call.argtypes = [ctypes.c_wchar_p]
    call.restype = ctypes.c_uint32
    result = call(path)
    if result == 0xffffffff:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def _owned(path, info):
    if os.name != 'nt':
        if hasattr(os, 'getuid') and info.st_uid != os.getuid():
            raise QueueError('Queue object is not owned by this user')
        if stat.S_ISDIR(info.st_mode) and info.st_mode & 0o022:
            raise QueueError('Queue directory is writable by other users')
        return
    # Python 2.7 has no ACL APIs; query the owner SID using stdlib ctypes.
    from ctypes import wintypes
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ptr = ctypes.c_void_p
    get_owner = advapi.GetNamedSecurityInfoW
    get_owner.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
                         ctypes.POINTER(ptr), ptr, ptr, ptr, ctypes.POINTER(ptr)]
    get_owner.restype = wintypes.DWORD
    owner, descriptor, token = ptr(), ptr(), wintypes.HANDLE()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ptr, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD)]
    advapi.EqualSid.argtypes = [ptr, ptr]
    kernel.LocalFree.argtypes = [ptr]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    code = get_owner(path, 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
    if code:
        raise ctypes.WinError(code)
    try:
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        user_sid = ctypes.cast(buffer, ctypes.POINTER(ptr))[0]
        if not advapi.EqualSid(owner, user_sid):
            raise QueueError('Queue object is not owned by this user')
    finally:
        if token:
            kernel.CloseHandle(token)
        kernel.LocalFree(descriptor)


def _path(value):
    if isinstance(value, string_types) and not isinstance(value, text_type):
        # Python 2 OS paths use the filesystem encoding (mbcs on Windows), not
        # necessarily UTF-8 like protocol JSON/display strings.
        value = value.decode(sys.getfilesystemencoding() or 'utf-8')
    value = _text(value)
    if not os.path.isabs(value):
        raise QueueError('An absolute local path is required')
    if '..' in value.replace('\\', '/').split('/'):
        raise QueueError('Parent traversal is not allowed')
    # Validate the spelling before abspath/GetFullPathName can silently trim
    # Windows trailing dots/spaces and turn an alias into a different path.
    if os.name == 'nt':
        drive, rest = os.path.splitdrive(value)
        if not re.match(r'^[A-Za-z]:\Z', drive) or ':' in rest:
            raise QueueError('UNC, device, and alternate stream paths are not allowed')
        for component in rest.replace('\\', '/').split('/'):
            if not component:
                continue
            stem = component.split('.', 1)[0].upper()
            if (component != component.rstrip(' .') or
                    stem in ('CON', 'PRN', 'AUX', 'NUL') or
                    re.match(r'^(COM|LPT)[1-9]\Z', stem)):
                raise QueueError('Windows path aliases and device names are not allowed')
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        if kernel.GetDriveTypeW(drive + '\\') not in (2, 3):
            raise QueueError('Queue files must be on a local disk')
    return os.path.abspath(value)


def _check(path, directory=None, owned=False):
    path = _path(path)
    # lstat every existing ancestor, not just the final component. Python 2's
    # lstat on Windows follows some reparse types, hence GetFileAttributesW.
    chain, cursor = [], path
    while True:
        chain.append(cursor)
        parent = os.path.dirname(cursor)
        if parent == cursor:
            break
        cursor = parent
    for part in reversed(chain):
        info = os.lstat(part)
        if stat.S_ISLNK(info.st_mode) or (os.name == 'nt' and _win_attributes(part) & 0x400):
            raise QueueError('Symlinks and reparse points are not allowed')
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise QueueError('Invalid path ancestor')
    if directory is True and not stat.S_ISDIR(info.st_mode):
        raise QueueError('Expected a directory')
    if directory is False and os.name == 'nt' and stat.S_ISREG(info.st_mode):
        # Maya 2020 Python 2 lstat returns zero inode/link counts on Windows.
        # fstat queries the actual handle and provides real values; never treat
        # a zero link count as permission to skip hardlink validation.
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0))
        try:
            info = os.fstat(fd)
            if _win_attributes(path) & 0x400:
                raise QueueError('Reparse point appeared while opening file')
        finally:
            os.close(fd)
    if directory is False and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise QueueError('Expected a regular single-link file')
    if owned:
        _owned(path, info)
    return info


def _mkdir(path):
    try:
        _check(path, directory=True, owned=True)
        return
    except OSError as error:
        if error.errno != errno.ENOENT:
            raise
    parent = os.path.dirname(path)
    if parent == path:
        raise QueueError('Cannot create queue directory')
    # Only missing parents are created. Existing parents need not be owned by
    # this user (e.g. C:\\Users); queue descendants are checked individually.
    try:
        _check(parent, directory=True)
    except OSError as error:
        if error.errno != errno.ENOENT:
            raise
        _mkdir(parent)
    try:
        os.mkdir(path, 0o700)
    except OSError as error:
        if error.errno != errno.EEXIST:
            raise
    _check(path, directory=True, owned=True)


def _layout(root=None):
    if root is None:
        if os.name == 'nt':
            # os.environ on Maya Python 2 exposes ANSI bytes; use the Unicode
            # Windows environment so non-ASCII user-profile names round-trip.
            get_env = ctypes.WinDLL('kernel32', use_last_error=True).GetEnvironmentVariableW
            get_env.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
            get_env.restype = ctypes.c_uint32
            buffer = ctypes.create_unicode_buffer(32768)
            size = get_env('LOCALAPPDATA', buffer, len(buffer))
            local = buffer.value if 0 < size < len(buffer) else None
        else:
            local = os.environ.get('LOCALAPPDATA')
        if not local:
            raise QueueError('LOCALAPPDATA is not configured')
        root = os.path.join(_path(local), 'RGBMoCapMayaConnect')
    root = _path(root)
    _mkdir(root)
    for name in ('receivers', 'routes', 'exports'):
        _mkdir(os.path.join(root, name))
    return root


def _queue_check(root, path, directory):
    # All queue descendants (not just leaves) must be owned and private.
    if not path.startswith(root + os.sep):
        raise QueueError('Path escaped queue root')
    _check(root, directory=True, owned=True)
    relative = path[len(root) + 1:].split(os.sep)
    current = root
    for index, component in enumerate(relative):
        current = os.path.join(current, component)
        _check(current, directory=directory if index == len(relative) - 1 else True, owned=True)


def _open_read(root, path):
    _queue_check(root, path, False)
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    try:
        before, actual = _check(path, directory=False), os.fstat(fd)
        if (before.st_dev, before.st_ino) != (actual.st_dev, actual.st_ino):
            raise QueueError('File changed while opening')
        _queue_check(root, path, False)
        return os.fdopen(fd, 'rb')
    except Exception:
        os.close(fd)
        raise


def _read_json(root, path):
    with _open_read(root, path) as stream:
        data = stream.read(MAX_JSON_BYTES + 1)
    if len(data) > MAX_JSON_BYTES:
        raise QueueError('JSON size limit exceeded')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise QueueError('Duplicate JSON key')
            result[key] = value
        return result
    try:
        result = json.loads(data.decode('utf-8'), object_pairs_hook=pairs)
    except (ValueError, UnicodeError, RuntimeError):
        raise QueueError('Invalid queue JSON')
    if not isinstance(result, dict):
        raise QueueError('Expected a JSON object')
    return result


def _replace(source, target):
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        move = kernel.MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        if not move(source, target, 0x1 | 0x8):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.rename(source, target)


def _atomic_json(root, path, value):
    data = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_JSON_BYTES:
        raise QueueError('JSON size limit exceeded')
    parent = os.path.dirname(path)
    _queue_check(root, parent, True)
    if os.path.lexists(path):
        _queue_check(root, path, False)
    temporary = os.path.join(parent, '.' + uuid.uuid4().hex + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _queue_check(root, temporary, False)
        _queue_check(root, parent, True)
        if os.path.lexists(path):
            _queue_check(root, path, False)
        _replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            _queue_check(root, temporary, False)
            os.unlink(temporary)


def _route(root, receiver_id):
    route = os.path.join(root, 'routes', _identifier(receiver_id))
    _queue_check(root, route, True)
    return route


def _receiver(root, receiver_id):
    receiver_id = _identifier(receiver_id)
    row = _read_json(root, os.path.join(root, 'receivers', receiver_id + '.json'))
    keys = set(('version', 'id', 'label', 'scene', 'heartbeat', 'created', 'pid'))
    if set(row) != keys or not _version(row['version']) or row['id'] != receiver_id:
        raise QueueError('Invalid receiver registry')
    _label(row['label'])
    if _scene(row['scene']) != row['scene']:
        raise QueueError('Invalid scene display name')
    now = time.time()
    heartbeat = _finite(row['heartbeat'], 0, 1e12)
    created = _finite(row['created'], 0, heartbeat)
    if not 0 <= now - heartbeat < LEASE_SECONDS or created > now:
        raise QueueError('Maya receiver is no longer active')
    if isinstance(row['pid'], bool) or not isinstance(row['pid'], integer_types) or row['pid'] <= 0:
        raise QueueError('Invalid receiver process')
    _route(root, receiver_id)
    return row


class Receiver(object):
    def __init__(self, label, scene='', root=None):
        self.label, self.scene = _label(label), _scene(scene)
        self.root = _layout(root)
        if len(os.listdir(os.path.join(self.root, 'receivers'))) >= MAX_RECEIVERS:
            raise QueueError('Receiver registry is full; archive stale registries')
        self._id = uuid.uuid4().hex
        self._closed = False
        self._created = time.time()
        # mkdir, not exist_ok: never inherit a previous instance's route.
        route = os.path.join(self.root, 'routes', self.id)
        os.mkdir(route, 0o700)
        _queue_check(self.root, route, True)
        self.heartbeat(self.scene)

    @property
    def id(self):
        return self._id

    def heartbeat(self, scene=''):
        if self._closed:
            raise QueueError('Receiver has been closed')
        self.label, self.scene = _label(self.label), _scene(scene)
        _route(self.root, self.id)
        row = dict(version=VERSION, id=self.id, label=self.label, scene=self.scene,
                   heartbeat=time.time(), created=self._created, pid=os.getpid())
        _atomic_json(self.root, os.path.join(self.root, 'receivers', self.id + '.json'), row)
        return row

    def close(self):
        if self._closed:
            return
        path = os.path.join(self.root, 'receivers', self.id + '.json')
        try:
            _queue_check(self.root, path, False)
            os.unlink(path)
        except OSError as error:
            if error.errno != errno.ENOENT:
                raise
        self._closed = True


def list_receivers(root=None):
    root = _layout(root)
    rows = []
    names = os.listdir(os.path.join(root, 'receivers'))
    if len(names) > MAX_RECEIVERS:
        raise QueueError('Receiver registry size limit exceeded')
    for name in sorted(names):
        if not name.endswith('.json') or not _ID.match(name[:-5]):
            continue
        try:
            rows.append(_receiver(root, name[:-5]))
        except (OSError, ValueError, UnicodeError, TypeError, KeyError, OverflowError):
            continue
    return rows


def _require_receiver(root, receiver_id):
    try:
        return _receiver(root, receiver_id)
    except (OSError, ValueError, UnicodeError, TypeError, KeyError, OverflowError):
        raise QueueError('Selected Maya receiver is unavailable or its lease expired')


def _stamp(info):
    # On Windows merely opening a file can update NTFS change-time (including
    # antivirus/archive metadata), so ctime is not a stable content fingerprint.
    result = (info.st_dev, info.st_ino, info.st_size,
              getattr(info, 'st_mtime_ns', info.st_mtime))
    if os.name != 'nt':
        result += (getattr(info, 'st_ctime_ns', info.st_ctime),)
    return result


def _copy_fbx(root, source, destination, cancelled=None):
    source = _path(source)
    before = _check(source, directory=False)
    if os.path.splitext(source)[1].lower() != '.fbx' or not 0 < before.st_size <= MAX_FBX_BYTES:
        raise QueueError('Expected a nonempty FBX within the size limit')
    _queue_check(root, os.path.dirname(destination), True)
    src_fd = os.open(source, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(src_fd, 'rb') as incoming:
        if _stamp(os.fstat(incoming.fileno())) != _stamp(before):
            raise QueueError('Source FBX changed before copying')
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
        fd = os.open(destination, flags, 0o600)
        with os.fdopen(fd, 'wb') as outgoing:
            count = 0
            while True:
                _cancel_check(cancelled)
                block = incoming.read(CHUNK_BYTES)
                if not block:
                    break
                count += len(block)
                if count > MAX_FBX_BYTES or count > before.st_size:
                    raise QueueError('Source FBX grew while copying')
                outgoing.write(block)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        if count != before.st_size or _stamp(os.fstat(incoming.fileno())) != _stamp(before):
            raise QueueError('Source FBX changed while copying')
    if _stamp(_check(source, directory=False)) != _stamp(before):
        raise QueueError('Source FBX was replaced while copying')
    _queue_check(root, destination, False)
    return count


def publish(receiver_id, fbx_path, label, fps, root=None):
    return publish_cancellable(receiver_id, fbx_path, label, fps, root=root)


def publish_cancellable(receiver_id, fbx_path, label, fps, root=None, cancelled=None):
    """Optional desktop extension: cancellation is honored until atomic commit.

    A returned job is committed even if cancellation was requested immediately
    afterwards. Callers must report it as queued, never as an import success.
    """
    _cancel_check(cancelled)
    receiver_id, label, fps = _identifier(receiver_id), _label(label), _fps(fps)
    root = _layout(root)
    _require_receiver(root, receiver_id)
    route = _route(root, receiver_id)
    # All job folders, including acknowledged and incomplete jobs, count toward
    # the bound. Never remove another writer's files to make room.
    if len(os.listdir(route)) >= MAX_JOBS:
        raise QueueError('Receiver route is full; archive assets or start a new receiver')
    job_id = uuid.uuid4().hex
    folder = os.path.join(route, job_id)
    os.mkdir(folder, 0o700)
    _queue_check(root, folder, True)
    partial = os.path.join(folder, 'motion.fbx.part')
    asset = os.path.join(folder, 'motion.fbx')
    size = _copy_fbx(root, fbx_path, partial, cancelled=cancelled)
    _replace(partial, asset)
    # Copying may take longer than a lease, so check again immediately before
    # publishing the only marker visible to pending().
    _require_receiver(root, receiver_id)
    row = dict(version=VERSION, id=job_id, receiver_id=receiver_id, label=label,
               fbx_path='motion.fbx', fps=fps, created=time.time(), size=size)
    _cancel_check(cancelled)
    _atomic_json(root, os.path.join(folder, 'job.json'), row)
    # Do not turn a successful commit into an apparent failure by rereading a
    # registry/asset that may change immediately after the atomic publication.
    result = dict(row)
    result['fbx_path'] = asset
    return result


def _job(root, receiver_id, job_id):
    route = _route(root, receiver_id)
    folder = os.path.join(route, _identifier(job_id))
    _queue_check(root, folder, True)
    row = _read_json(root, os.path.join(folder, 'job.json'))
    keys = set(('version', 'id', 'receiver_id', 'label', 'fbx_path', 'fps', 'created', 'size'))
    if (set(row) != keys or not _version(row['version']) or row['id'] != job_id or
            row['receiver_id'] != receiver_id or row['fbx_path'] != 'motion.fbx'):
        raise QueueError('Invalid addressed job')
    _label(row['label'])
    row['fps'] = _fps(row['fps'])
    _finite(row['created'], 0, time.time())
    size = row['size']
    if isinstance(size, bool) or not isinstance(size, integer_types) or not 0 < size <= MAX_FBX_BYTES:
        raise QueueError('Invalid FBX size')
    asset = os.path.join(folder, 'motion.fbx')
    _queue_check(root, asset, False)
    if os.stat(asset).st_size != size:
        raise QueueError('FBX does not match completed job')
    row['fbx_path'] = asset
    return row


def _received(root, receiver_id, job_id):
    path = os.path.join(root, 'routes', receiver_id, job_id, 'receipt.json')
    if not os.path.lexists(path):
        return False
    row = _read_json(root, path)
    if (set(row) != set(('version', 'receiver_id', 'id', 'received')) or
            not _version(row['version']) or row['receiver_id'] != receiver_id or row['id'] != job_id):
        raise QueueError('Invalid receipt')
    _finite(row['received'], 0, time.time())
    return True


def pending(receiver_id, root=None):
    receiver_id = _identifier(receiver_id)
    root = _layout(root)
    try:
        _require_receiver(root, receiver_id)
    except QueueError:
        return []
    route = _route(root, receiver_id)
    names = os.listdir(route)
    if len(names) > MAX_JOBS:
        raise QueueError('Receiver route size limit exceeded')
    rows = []
    for name in sorted(names):
        if not _ID.match(name):
            continue
        try:
            row = _job(root, receiver_id, name)
            if not _received(root, receiver_id, name):
                rows.append(row)
        except (OSError, ValueError, UnicodeError, TypeError, KeyError, OverflowError):
            continue
    return sorted(rows, key=lambda row: (row['created'], row['id']))


def acknowledge(receiver_id, job_id, root=None):
    receiver_id, job_id = _identifier(receiver_id), _identifier(job_id)
    root = _layout(root)
    _require_receiver(root, receiver_id)
    _job(root, receiver_id, job_id)
    if not _received(root, receiver_id, job_id):
        path = os.path.join(root, 'routes', receiver_id, job_id, 'receipt.json')
        _atomic_json(root, path, dict(version=VERSION, receiver_id=receiver_id,
                                      id=job_id, received=time.time()))
    return True


def create_export_directory(root=None):
    """Desktop staging only; no job is visible until publish() succeeds."""
    root = _layout(root)
    exports = os.path.join(root, 'exports')
    if len(os.listdir(exports)) >= MAX_JOBS:
        raise QueueError('Export staging is full; archive abandoned exports')
    folder = os.path.join(exports, uuid.uuid4().hex)
    os.mkdir(folder, 0o700)
    _queue_check(root, folder, True)
    return folder


def remove_export_directory(folder, root=None):
    """Remove only an owned staging folder and its known motion.fbx, not jobs."""
    root, folder = _layout(root), _path(folder)
    if os.path.dirname(folder) != os.path.join(root, 'exports'):
        raise QueueError('Not an export staging directory')
    _identifier(os.path.basename(folder))
    _queue_check(root, folder, True)
    asset = os.path.join(folder, 'motion.fbx')
    if os.path.lexists(asset):
        _queue_check(root, asset, False)
        os.unlink(asset)
    # Refuse recursive deletion: unknown files belong to their creator.
    os.rmdir(folder)
