# -*- coding: utf-8 -*-
"""Standalone library tests for Python 2.7 or 3; no Maya scene, Qt, or user data."""
from __future__ import unicode_literals

import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest


LIBRARY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'motion_library.py')
library = types.ModuleType(str('motion_library_test'))
library.__file__ = LIBRARY_PATH
with open(LIBRARY_PATH, 'rb') as stream:
    eval(compile(stream.read(), LIBRARY_PATH, 'exec'), library.__dict__)


@contextlib.contextmanager
def patched(obj, name, value):
    original = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, original)


def read(path):
    with open(path, 'rb') as stream:
        return stream.read()


def write(path, content):
    with open(path, 'wb') as stream:
        stream.write(content)


def write_json(path, value):
    write(path, json.dumps(value).encode('utf-8'))


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix='rgbmocap-library-test-')
        self.root = os.path.join(self.temp, 'library')
        self.source = os.path.join(self.temp, 'source.FBX')
        self.payload = b'Kaydara FBX Binary  \x00\x1a\x00synthetic-library-test'
        write(self.source, self.payload)

    def tearDown(self):
        shutil.rmtree(self.temp)

    def save(self, name='Take', trim=None):
        return library.save(self.source, name, trim, root=self.root)

    def manifest(self, row):
        return os.path.join(os.path.dirname(row['fbx_path']), 'entry.json')

    @contextlib.contextmanager
    def directory_link(self, target, path):
        if os.name == 'nt':
            with open(os.devnull, 'wb') as quiet:
                result = subprocess.call(['cmd.exe', '/d', '/c', 'mklink', '/J', path, target],
                                         stdout=quiet, stderr=quiet)
            if result:
                self.skipTest('Creating a temporary Windows junction is unavailable')
            remove = os.rmdir
        else:
            os.symlink(target, path)
            remove = os.unlink
        try:
            yield
        finally:
            remove(path)

    def hardlink(self, path, target):
        if hasattr(os, 'link'):
            os.link(target, path)
        else:
            call = ctypes.WinDLL('kernel32', use_last_error=True).CreateHardLinkW
            call.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]
            if not call(path, target, None):
                raise ctypes.WinError(ctypes.get_last_error())

    def test_read_only_lookup_does_not_create_a_library(self):
        self.assertEqual(library.list_entries(root=self.root), [])
        self.assertIsNone(library.get_entry('a' * 32, root=self.root))
        self.assertFalse(os.path.exists(self.root))

    def test_default_library_is_separate_from_connect_queue(self):
        with patched(library, '_local_appdata', lambda: self.temp):
            self.assertEqual(library.list_entries(), [])
            row = library.save(self.source, 'Favorite')
            self.assertEqual(library.get_entry(row['id']), row)
            self.assertEqual(library.list_entries(), [row])
        self.assertTrue(row['fbx_path'].startswith(os.path.join(
            self.temp, 'RGBMoCapMayaLibrary') + os.sep))
        self.assertFalse(os.path.exists(os.path.join(self.temp, 'RGBMoCapMayaConnect')))

    def test_unicode_roundtrip_copies_original_and_keeps_only_local_metadata(self):
        self.root = os.path.join(self.temp, '本机收藏')
        self.source = os.path.join(self.temp, '原始动作.fbx')
        write(self.source, self.payload)
        trim = (-12.0 / 29.97, 107.0 / 29.97)
        row = self.save('  舞步 \U0001f57a  ', trim)
        self.assertEqual(set(row), set(('id', 'label', 'fbx_path', 'trim_seconds')))
        self.assertEqual(row['trim_seconds'], trim)
        self.assertEqual(row['label'], '舞步 \U0001f57a')
        self.assertNotEqual(row['fbx_path'], self.source)
        self.assertEqual(read(row['fbx_path']), self.payload)
        self.assertEqual(read(self.source), self.payload)
        metadata = read(self.manifest(row))
        disk = json.loads(metadata.decode('utf-8'))
        self.assertEqual(set(disk), set(('id', 'label', 'trim_seconds', 'size', 'version')))
        self.assertEqual(disk['trim_seconds'], list(trim))
        self.assertEqual(disk['size'], len(self.payload))
        os.unlink(self.source)
        self.assertEqual(library.get_entry(row['id'], root=self.root), row)
        self.assertEqual(library.list_entries(root=self.root), [row])
        self.assertEqual(read(row['fbx_path']), self.payload)
        self.assertEqual(read(self.manifest(row)), metadata)

    def test_repeated_saves_never_overwrite_and_allow_no_trim_or_single_frame(self):
        first = self.save('Same')
        write(self.source, b'another FBX')
        second = self.save('Same', (2.5, 2.5))
        third = self.save('alphabetical')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(read(first['fbx_path']), self.payload)
        self.assertEqual(read(second['fbx_path']), b'another FBX')
        rows = library.list_entries(root=self.root)
        self.assertEqual(rows[0], third)
        self.assertEqual({row['id'] for row in rows[1:]}, {first['id'], second['id']})
        self.assertIsNone(library.get_entry(first['id'], root=self.root)['trim_seconds'])
        self.assertEqual(library.get_entry(second['id'], root=self.root)['trim_seconds'], (2.5, 2.5))
        original_id = library.uuid.UUID(hex=first['id'])
        with patched(library.uuid, 'uuid4', lambda: original_id):
            with self.assertRaises(library.LibraryError):
                self.save('Would overwrite')
        self.assertEqual(read(first['fbx_path']), self.payload)
        self.assertEqual(library.list_entries(root=self.root), rows)

    def test_only_complete_renamed_entry_is_listed(self):
        old = self.save('First')
        write_manifest = library._write_manifest

        def observed(root, stage, manifest):
            self.assertEqual(library.list_entries(root=root), [old])
            write_manifest(root, stage, manifest)
            self.assertEqual(library.list_entries(root=root), [old])
            self.assertIsNone(library.get_entry(manifest['id'], root=root))

        with patched(library, '_write_manifest', observed):
            new = self.save('Second')
        self.assertEqual(library.list_entries(root=self.root), [old, new])
        self.assertEqual(set(os.listdir(self.root)), {old['id'], new['id']})

    def test_interrupted_save_cleans_only_its_unpublished_files(self):
        old = self.save()
        abandoned = os.path.join(self.root, '.staging-' + 'f' * 32)
        os.mkdir(abandoned)
        untouched = os.path.join(abandoned, 'motion.fbx')
        write(untouched, b'unrelated staging file')
        before = set(os.listdir(self.root))
        with patched(library.os, 'rename', lambda *_: self.raise_write_error()):
            with self.assertRaises(library.LibraryError):
                self.save('Second')
        self.assertEqual(set(os.listdir(self.root)), before)
        self.assertEqual(read(untouched), b'unrelated staging file')
        self.assertEqual(library.list_entries(root=self.root), [old])

    @staticmethod
    def raise_write_error():
        raise OSError('simulated publish failure')

    def test_untrusted_inputs_are_bounded(self):
        for label in ('', ' ', 'x' * 257, 'new\nline', 'x\x00y', 'x\x7fy',
                      '\ud800', '/private/source.fbx', 'D:\\private\\source.fbx', None):
            with self.assertRaises(library.LibraryError):
                self.save(label)
        for trim in ((0,), (0, 1, 2), (2, 1), ('1', 2), (True, 2), (float('nan'), 2),
                     (0, float('inf')), (-10 ** 13, 0), (0, 10 ** 1000), {'a': 1}):
            with self.assertRaises(library.LibraryError):
                self.save('Valid', trim)
        for id in ('..', '../outside', 'a\\b', 'C:stream', 'd' * 31, 'A' * 32, 'a' * 33, None):
            self.assertIsNone(library.get_entry(id, root=self.root))
        self.assertFalse(os.path.exists(self.root))

    def test_source_must_be_local_regular_nonempty_fbx_within_limit(self):
        empty = os.path.join(self.temp, 'empty.fbx')
        write(empty, b'')
        wrong = os.path.join(self.temp, 'wrong.txt')
        write(wrong, self.payload)
        for path in (empty, wrong, os.path.join(self.temp, 'missing.fbx'), self.temp, 'relative.fbx',
                     os.path.join(self.temp, '..', 'outside.fbx')):
            with self.assertRaises(library.LibraryError):
                library.save(path, 'Invalid', root=self.root)
        with patched(library._files, 'MAX_FBX_BYTES', len(self.payload) - 1):
            with self.assertRaises(library.LibraryError):
                self.save()
        self.assertEqual(os.listdir(self.root), [])

    def test_malformed_or_tampered_entries_are_ignored_without_repair(self):
        valid, bad = self.save('A'), self.save('B')
        manifest = self.manifest(bad)
        original = read(manifest)
        for key, value in (('version', True), ('version', 1.0), ('id', 'e' * 32),
                           ('trim_seconds', [0, float('nan')]), ('trim_seconds', [1, 0]),
                           ('label', '  '), ('label', '\udc00'), ('size', len(self.payload) + 1),
                           ('size', 0), ('size', True), ('fbx_path', self.source),
                           ('fbx_path', '../../source.FBX')):
            disk = json.loads(original.decode('utf-8'))
            disk[key] = value
            write_json(manifest, disk)
            self.assertIsNone(library.get_entry(bad['id'], root=self.root), key)
            self.assertEqual(library.list_entries(root=self.root), [valid])
            self.assertEqual(json.loads(read(manifest).decode('utf-8')).get('id'), disk['id'])
        for data in (b'\xff', b'{}', b'{"id": "a", "id": "b"}', b' ' * 16385 + original):
            write(manifest, data)
            self.assertIsNone(library.get_entry(bad['id'], root=self.root))
            self.assertEqual(read(manifest), data)
        write(manifest, original)
        write(bad['fbx_path'], b'length mismatch')
        self.assertEqual(library.list_entries(root=self.root), [valid])
        os.unlink(bad['fbx_path'])
        self.assertIsNone(library.get_entry(bad['id'], root=self.root))

    def test_junction_or_symlink_on_root_source_and_entry_is_rejected(self):
        row = self.save()
        alias = os.path.join(self.temp, 'alias')
        with self.directory_link(self.root, alias):
            with self.assertRaises(library.LibraryError):
                library.list_entries(root=alias)
            with self.assertRaises(library.LibraryError):
                self.save_into(os.path.join(alias, 'missing'))
        with self.directory_link(self.temp, alias):
            with self.assertRaises(library.LibraryError):
                library.save(os.path.join(alias, 'source.FBX'), 'Via link', root=self.root)
        linked_id = 'f' * 32
        linked_entry = os.path.join(self.root, linked_id)
        disk = json.loads(read(self.manifest(row)).decode('utf-8'))
        disk['id'] = linked_id
        external = os.path.join(self.temp, 'external')
        os.mkdir(external)
        write_json(os.path.join(external, 'entry.json'), disk)
        write(os.path.join(external, 'motion.fbx'), self.payload)
        with self.directory_link(external, linked_entry):
            self.assertIsNone(library.get_entry(linked_id, root=self.root))
            self.assertEqual(library.list_entries(root=self.root), [row])
        self.assertEqual(read(os.path.join(external, 'motion.fbx')), self.payload)

    def save_into(self, root):
        return library.save(self.source, 'Take', root=root)

    def test_hardlinked_source_asset_and_manifest_are_rejected(self):
        row = self.save()
        alias = os.path.join(self.temp, 'hardlink.fbx')
        self.hardlink(alias, self.source)
        try:
            with self.assertRaises(library.LibraryError):
                library.save(alias, 'Via hardlink', root=self.root)
        finally:
            os.unlink(alias)
        for path in (row['fbx_path'], self.manifest(row)):
            alternate = os.path.join(self.temp, 'hardlink')
            self.hardlink(alternate, path)
            try:
                self.assertIsNone(library.get_entry(row['id'], root=self.root))
                self.assertEqual(library.list_entries(root=self.root), [])
            finally:
                os.unlink(alternate)
        self.assertEqual(library.get_entry(row['id'], root=self.root), row)

    def test_capacity_error_never_removes_or_overwrites_existing_entries(self):
        first = self.save()
        with patched(library, 'MAX_ENTRIES', 1):
            with self.assertRaises(library.LibraryError):
                self.save()
            self.assertEqual(library.list_entries(root=self.root), [first])
        self.assertEqual(os.listdir(self.root), [first['id']])
        self.assertEqual(read(first['fbx_path']), self.payload)


if __name__ == '__main__':
    unittest.main()
