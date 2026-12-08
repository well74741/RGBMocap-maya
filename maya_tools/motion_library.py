# -*- coding: utf-8 -*-
"""Local, append-only library for FBXs already accepted by Maya Connect.

This is a data-only store, not an FBX parser. The caller validates the source
skeleton/animation before saving and again when importing a library copy. Only
complete UUID directories are published. The filesystem checks share the local
same-user trust boundary documented in connect_queue.py.
"""
from __future__ import unicode_literals

import ctypes
import errno
import json
import ntpath
import os
import types
import uuid


def _load_file_helpers():
    # The Maya shelf executes siblings by path without changing sys.path.
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'connect_queue.py')
    helpers = types.ModuleType(str('_rgbmocap_library_files'))
    helpers.__file__ = path
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), str('connect_queue.py'), 'exec'), helpers.__dict__)
    return helpers


_files = _load_file_helpers()
MAX_ENTRIES = 1024
MAX_FBX_BYTES = _files.MAX_FBX_BYTES
MAX_ABS_TRIM_SECONDS = 1e12
_VERSION = 1
_ASSET = 'motion.fbx'
_MANIFEST = 'entry.json'
_KEYS = frozenset(('version', 'id', 'label', 'trim_seconds', 'size'))


class LibraryError(ValueError):
    """Invalid input, unsafe library root, or failed storage operation."""


def _local_appdata():
    if os.name != 'nt':
        return os.environ.get('LOCALAPPDATA')
    # Python 2's os.environ can lose characters outside the Windows ANSI page.
    get_env = ctypes.WinDLL('kernel32', use_last_error=True).GetEnvironmentVariableW
    get_env.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    get_env.restype = ctypes.c_uint32
    buffer = ctypes.create_unicode_buffer(32768)
    size = get_env('LOCALAPPDATA', buffer, len(buffer))
    return buffer.value if 0 < size < len(buffer) else None


def _root(root, create=False):
    try:
        if root is None:
            local = _local_appdata()
            if not local:
                raise LibraryError('LOCALAPPDATA is not configured')
            root = os.path.join(_files._path(local), 'RGBMoCapMayaLibrary')
        root = _files._path(root)
        if os.path.dirname(root) == root:
            raise LibraryError('The motion library requires a dedicated folder')
        if create:
            _files._mkdir(root)
        else:
            try:
                _files._check(root, directory=True, owned=True)
            except EnvironmentError as error:
                if error.errno == errno.ENOENT:
                    return None
                raise
        return root
    except _files.QueueError as error:
        raise LibraryError(*error.args)
    except (EnvironmentError, UnicodeError):
        raise LibraryError('The motion library folder is unavailable')


def _names(root):
    try:
        names = os.listdir(root)
    except EnvironmentError:
        raise LibraryError('Cannot list the motion library folder')
    if len(names) > MAX_ENTRIES:
        raise LibraryError('Motion library folder limit exceeded; no entries were removed')
    return names


def _label(label):
    if not isinstance(label, _files.string_types):
        raise LibraryError('Expected a text label')
    label = _files._label(label).strip()
    # Validate surrogates on both narrow Python 2 and Python 3. A label is a
    # display name, never an absolute filename copied into the manifest.
    label = label.encode('utf-16-le').decode('utf-16-le')
    if label.startswith(('/', '\\')) or ntpath.isabs(label):
        raise LibraryError('Use a display name, not an absolute path')
    if any(127 <= ord(character) <= 159 for character in label):
        raise LibraryError('Control characters are not allowed in labels')
    return label


def _trim(seconds):
    if seconds is None:
        return None
    if not isinstance(seconds, (list, tuple)) or len(seconds) != 2:
        raise LibraryError('Expected two absolute source positions in seconds')
    first, last = (_files._finite(value, -MAX_ABS_TRIM_SECONDS, MAX_ABS_TRIM_SECONDS)
                   for value in seconds)
    if first > last:
        raise LibraryError('Preferred range starts after it ends')
    return first, last


def _row(folder, entry_id, label, trim):
    return dict(id=entry_id, label=label, fbx_path=os.path.join(folder, _ASSET),
                trim_seconds=trim)


def _write_manifest(root, stage, manifest):
    data = json.dumps(manifest, ensure_ascii=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')
    if len(data) > _files.MAX_JSON_BYTES:
        raise LibraryError('Motion library manifest size limit exceeded')
    _files._queue_check(root, stage, True)
    path = os.path.join(stage, _MANIFEST)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    _files._queue_check(root, path, False)


def _discard_stage(root, stage):
    # Do not recurse, follow links, or clean pre-existing/abandoned folders.
    # If cleanup cannot be done safely the unpublished folder stays invisible.
    try:
        _files._queue_check(root, stage, True)
        for filename in (_MANIFEST, _ASSET):
            path = os.path.join(stage, filename)
            if os.path.lexists(path):
                _files._queue_check(root, path, False)
                os.unlink(path)
        os.rmdir(stage)
    except (EnvironmentError, _files.QueueError):
        pass


def save(path, label, trim_seconds=None, root=None):
    """Keep a byte-for-byte copy of an accepted FBX and return its library row.

    ``trim_seconds`` is (source first frame / scene FPS, source last frame /
    scene FPS), not an offset from the motion start. It never changes the FBX.
    Each successful call adds a new entry, even if another has the same label.
    """
    try:
        label, trim = _label(label), _trim(trim_seconds)
        path = _files._path(path)
        root = _root(root, create=True)
        entry_id = _files._identifier(uuid.uuid4().hex)
        stage = os.path.join(root, '.staging-' + entry_id)
        folder = os.path.join(root, entry_id)
        if os.path.lexists(folder):
            raise LibraryError('Motion library entry ID already exists; nothing was overwritten')
        # mkdir reserves this UUID across concurrent writers on every platform.
        os.mkdir(stage, 0o700)
        published = False
        try:
            _names(root)  # Includes this reservation, so publication adds no item.
            size = _files._copy_fbx(root, path, os.path.join(stage, _ASSET))
            manifest = dict(version=_VERSION, id=entry_id, label=label,
                            trim_seconds=trim, size=size)
            _write_manifest(root, stage, manifest)
            _files._queue_check(root, stage, True)
            _files._queue_check(root, os.path.join(stage, _ASSET), False)
            if os.path.lexists(folder):
                raise LibraryError('Motion library entry ID already exists; nothing was overwritten')
            row = _row(folder, entry_id, label, trim)
            # One same-volume rename publishes both files. Windows refuses to
            # replace any target; POSIX cannot replace a published nonempty dir.
            os.rename(stage, folder)
            published = True
            return row
        finally:
            if not published:
                _discard_stage(root, stage)
    except _files.QueueError as error:
        raise LibraryError(*error.args)
    except (EnvironmentError, UnicodeError):
        raise LibraryError('Cannot save the FBX to the motion library')


def _read_entry(root, entry_id):
    folder = os.path.join(root, entry_id)
    try:
        manifest = _files._read_json(root, os.path.join(folder, _MANIFEST))
        version = manifest.get('version')
        if (set(manifest) != _KEYS or isinstance(version, bool) or
                not isinstance(version, _files.integer_types) or version != _VERSION or
                manifest['id'] != entry_id):
            return None
        label, trim = _label(manifest['label']), _trim(manifest['trim_seconds'])
        size = manifest['size']
        if (label != manifest['label'] or isinstance(size, bool) or
                not isinstance(size, _files.integer_types) or not 0 < size <= MAX_FBX_BYTES):
            return None
        row = _row(folder, entry_id, label, trim)
        with _files._open_read(root, row['fbx_path']) as stream:
            if os.fstat(stream.fileno()).st_size != size:
                return None
        return row
    except (EnvironmentError, UnicodeError, _files.QueueError, LibraryError):
        return None


def get_entry(id, root=None):
    """Return a validated row, or None for an invalid or unavailable entry."""
    try:
        entry_id = _files._identifier(id)
    except (_files.QueueError, UnicodeError):
        return None
    root = _root(root)
    return _read_entry(root, entry_id) if root is not None else None


def list_entries(root=None):
    """Return valid rows in label order; do not create or repair any files."""
    root = _root(root)
    if root is None:
        return []
    rows = []
    for name in _names(root):
        if _files._ID.match(name):
            row = _read_entry(root, name)
            if row is not None:
                rows.append(row)
    return sorted(rows, key=lambda row: (row['label'].lower(), row['id']))
