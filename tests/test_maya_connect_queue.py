# -*- coding: utf-8 -*-
"""Stdlib protocol tests; optional offscreen Qt sender tests on desktop Python.

No Maya scene, rig asset, inference model, or real FBX exporter is loaded.
The protocol subset also runs directly with Maya 2020 mayapy (Python 2.7).
"""
from __future__ import unicode_literals

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if sys.version_info[0] >= 3:
    from maya_tools import connect_queue as queue
else:
    queue = types.ModuleType(b'connect_queue_test')
    queue.__file__ = os.path.join(ROOT, 'maya_tools', 'connect_queue.py')
    with open(queue.__file__, 'rb') as stream:
        eval(compile(stream.read(), queue.__file__, 'exec'), queue.__dict__)


@contextlib.contextmanager
def patched(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def read_json(path):
    with open(path, 'rb') as stream:
        return json.loads(stream.read().decode('utf-8'))


def write_json(path, value):
    with open(path, 'wb') as stream:
        stream.write(json.dumps(value).encode('utf-8'))


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix='maya-connect-test-')
        self.root = os.path.join(self.temp, 'queue')
        self.source = os.path.join(self.temp, 'source.fbx')
        self.payload = b'Kaydara FBX Binary  \x00\x1a\x00test-completed-data'
        with open(self.source, 'wb') as stream:
            stream.write(self.payload)
        self.receiver = queue.Receiver('Maya 2020', root=self.root)

    def tearDown(self):
        shutil.rmtree(self.temp)

    def send(self, receiver=None):
        return queue.publish((receiver or self.receiver).id, self.source, 'Take 1', 29.97, root=self.root)

    def registry(self, receiver=None):
        return os.path.join(self.root, 'receivers', (receiver or self.receiver).id + '.json')

    def job_path(self, job, filename='job.json'):
        return os.path.join(self.root, 'routes', self.receiver.id, job['id'], filename)

    @contextlib.contextmanager
    def link(self, target, path, directory=False):
        junction = False
        try:
            os.symlink(target, path, target_is_directory=directory)
        except (AttributeError, OSError, NotImplementedError, TypeError):
            if os.name != 'nt' or not directory:
                self.skipTest('Symlink creation is unavailable for this user')
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            result = subprocess.call(['cmd', '/c', 'mklink', '/J', path, target],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=startup)
            if result:
                self.skipTest('Junction creation is unavailable')
            junction = True
        try:
            yield
        finally:
            if junction:
                os.rmdir(path)
            else:
                os.unlink(path)

    def test_roundtrip_is_copy_not_source_and_ack_retains_assets(self):
        job = self.send()
        for name in ('id', 'label', 'fbx_path', 'fps'):
            self.assertIn(name, job)
        self.assertNotEqual(job['fbx_path'], self.source)
        with open(job['fbx_path'], 'rb') as stream:
            self.assertEqual(stream.read(), self.payload)
        with open(self.source, 'wb') as stream:
            stream.write(b'changed')
        self.assertEqual(queue.pending(self.receiver.id, self.root), [job])
        self.assertTrue(queue.acknowledge(self.receiver.id, job['id'], self.root))
        self.assertTrue(queue.acknowledge(self.receiver.id, job['id'], self.root))
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])
        self.assertTrue(os.path.isfile(job['fbx_path']))
        self.assertTrue(os.path.isfile(self.job_path(job)))
        self.assertTrue(os.path.isfile(self.job_path(job, 'receipt.json')))

    def test_registry_label_scene_privacy_and_heartbeat(self):
        self.receiver.label = 'Maya renamed'
        self.receiver.heartbeat('C:/private/scenes/动画.ma')
        row = queue.list_receivers(self.root)[0]
        self.assertEqual(row['scene'], '动画.ma')
        self.assertEqual(row['label'], 'Maya renamed')
        self.assertEqual(row['id'], self.receiver.id)
        job = self.send()
        disk = read_json(self.job_path(job))
        self.assertNotIn('scene', disk)
        self.assertNotIn('project', disk)
        self.assertEqual(disk['fbx_path'], 'motion.fbx')

    def test_lease_expires_at_30_seconds_and_heartbeat_revives_same_live_instance(self):
        row = read_json(self.registry())
        with patched(queue.time, 'time', lambda: row['heartbeat'] + 29.99):
            self.assertEqual(len(queue.list_receivers(self.root)), 1)
        with patched(queue.time, 'time', lambda: row['heartbeat'] + 30):
            self.assertEqual(queue.list_receivers(self.root), [])
            with self.assertRaises(queue.QueueError):
                self.send()
            self.receiver.heartbeat('new.ma')
            self.assertEqual(len(queue.list_receivers(self.root)), 1)

    def test_future_or_nan_lease_not_advertised(self):
        row = read_json(self.registry())
        for value in (time.time() + 60, float('nan'), float('inf'), 'today', True):
            row['heartbeat'] = value
            write_json(self.registry(), row)
            self.assertEqual(queue.list_receivers(self.root), [])

    def test_close_only_removes_own_registry_and_never_resurrects(self):
        other = queue.Receiver('Another Maya', root=self.root)
        job = self.send()
        self.receiver.close()
        self.receiver.close()
        self.assertEqual([r['id'] for r in queue.list_receivers(self.root)], [other.id])
        self.assertTrue(os.path.isfile(job['fbx_path']))
        self.assertTrue(os.path.isdir(os.path.dirname(job['fbx_path'])))
        with self.assertRaises(queue.QueueError):
            self.receiver.heartbeat()
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])
        with self.assertRaises(queue.QueueError):
            self.send()

    def test_instance_id_cannot_be_readdressed_to_another_receiver(self):
        other = queue.Receiver('Other', root=self.root)
        with self.assertRaises(AttributeError):
            self.receiver.id = other.id
        self.receiver.close()
        self.assertTrue(os.path.isfile(self.registry(other)))

    def test_routes_are_unique_even_same_label_and_process(self):
        job = self.send()
        other = queue.Receiver('Maya 2020', root=self.root)
        self.assertNotEqual(other.id, self.receiver.id)
        self.assertEqual(queue.pending(other.id, self.root), [])
        with self.assertRaises((queue.QueueError, OSError)):
            queue.acknowledge(other.id, job['id'], self.root)
        self.assertEqual(queue.pending(self.receiver.id, self.root), [job])

    def test_unsafe_ids_rejected_on_every_addressed_api(self):
        for value in ('../outside', '..', 'a/b', 'a\\b', 'c:stream', '', 'A' * 32, 'f' * 33, None):
            for call in (lambda: queue.pending(value, self.root),
                         lambda: queue.publish(value, self.source, 'take', 30, self.root),
                         lambda: queue.acknowledge(value, 'f' * 32, self.root),
                         lambda: queue.acknowledge(self.receiver.id, value, self.root)):
                with self.assertRaises((queue.QueueError, UnicodeError)):
                    call()

    def test_fps_is_finite_numeric_positive_and_bounded(self):
        for fps in (None, True, False, '30', 0, -1, float('nan'), float('inf'), 1001, 10 ** 1000):
            with self.assertRaises(queue.QueueError):
                queue.publish(self.receiver.id, self.source, 'take', fps, self.root)
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])

    def test_unicode_filesystem_and_display_strings(self):
        root = os.path.join(self.temp, '本地队列')
        source = os.path.join(self.temp, '动作.fbx')
        with open(source, 'wb') as stream:
            stream.write(self.payload)
        receiver = queue.Receiver('动画接收器', '场景.ma', root=root)
        job = queue.publish(receiver.id, source, '人物动作', 24, root=root)
        self.assertEqual(queue.pending(receiver.id, root)[0]['label'], '人物动作')
        self.assertEqual(queue.list_receivers(root)[0]['scene'], '场景.ma')
        queue.acknowledge(receiver.id, job['id'], root)
        receiver.close()

    def test_text_bounds(self):
        for label in ('', ' ', 'x' * 257, 'bad\nlabel', 'null\x00label'):
            with self.assertRaises(queue.QueueError):
                queue.publish(self.receiver.id, self.source, label, 30, self.root)
        with self.assertRaises(queue.QueueError):
            self.receiver.heartbeat('x' * 257)

    def test_invalid_job_fields_and_paths_are_never_pending(self):
        job = self.send()
        path = self.job_path(job)
        original = read_json(path)
        invalid = [('id', 'e' * 32), ('receiver_id', 'e' * 32), ('fbx_path', '../source.fbx'),
                   ('fbx_path', self.source), ('fbx_path', 'motion.fbx:evil'), ('fps', float('nan')),
                   ('fps', True), ('version', 2), ('version', True), ('size', True),
                   ('size', len(self.payload) + 1), ('size', float('inf')), ('created', float('inf')),
                   ('command', 'do not execute')]
        for key, value in invalid:
            row = dict(original)
            row[key] = value
            write_json(path, row)
            self.assertEqual(queue.pending(self.receiver.id, self.root), [], (key, value))
        write_json(path, original)
        self.assertEqual(queue.pending(self.receiver.id, self.root), [job])

    def test_oversized_and_duplicate_key_json_rejected(self):
        job = self.send()
        path = self.job_path(job)
        with open(path, 'wb') as stream:
            stream.write(b' ' * (queue.MAX_JSON_BYTES + 1))
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])
        with open(path, 'wb') as stream:
            stream.write(b'{"id": "first", "id": "second"}')
        with self.assertRaises(queue.QueueError):
            queue._read_json(self.root, path)
        with open(self.registry(), 'wb') as stream:
            stream.write(b' ' * (queue.MAX_JSON_BYTES + 1))
        self.assertEqual(queue.list_receivers(self.root), [])

    def test_wrong_registry_id_version_or_extra_fields_rejected(self):
        original = read_json(self.registry())
        for key, value in (('id', 'a' * 32), ('version', True), ('version', 99),
                           ('pid', float('nan')), ('command', 'ignored')):
            row = dict(original)
            row[key] = value
            write_json(self.registry(), row)
            self.assertEqual(queue.list_receivers(self.root), [])

    def test_incomplete_and_corrupt_assets_not_pending(self):
        route = os.path.join(self.root, 'routes', self.receiver.id)
        os.mkdir(os.path.join(route, 'a' * 32))
        job = self.send()
        with open(job['fbx_path'], 'wb') as stream:
            stream.write(b'partial')
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])
        with self.assertRaises(queue.QueueError):
            queue.acknowledge(self.receiver.id, job['id'], self.root)

    def test_json_publication_occurs_after_complete_fbx_and_fresh_lease(self):
        original = queue._atomic_json
        seen = []
        def inspect(root, path, row):
            if os.path.basename(path) == 'job.json':
                seen.append(path)
                self.assertEqual(queue.pending(self.receiver.id, self.root), [])
                asset = os.path.join(os.path.dirname(path), 'motion.fbx')
                with open(asset, 'rb') as stream:
                    self.assertEqual(stream.read(), self.payload)
            return original(root, path, row)
        with patched(queue, '_atomic_json', inspect):
            job = self.send()
        self.assertEqual(len(seen), 1)
        self.assertEqual(queue.pending(self.receiver.id, self.root), [job])

    def test_receiver_vanishes_during_copy_no_job_is_committed(self):
        original = queue._copy_fbx
        def copy_then_close(*args, **kwargs):
            result = original(*args, **kwargs)
            self.receiver.close()
            return result
        with patched(queue, '_copy_fbx', copy_then_close):
            with self.assertRaises(queue.QueueError):
                self.send()
        route = os.path.join(self.root, 'routes', self.receiver.id)
        self.assertFalse(any(os.path.isfile(os.path.join(route, name, 'job.json')) for name in os.listdir(route)))

    def test_cancel_mid_copy_never_publishes_json(self):
        calls = [0]
        def cancelled():
            calls[0] += 1
            return calls[0] >= 3
        with patched(queue, 'CHUNK_BYTES', 4):
            with self.assertRaises(queue.PublishCancelled):
                queue.publish_cancellable(self.receiver.id, self.source, 'take', 30, self.root, cancelled)
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])

    def test_source_replaced_after_copy_is_rejected(self):
        original = queue._stamp
        calls = [0]
        def changing(info):
            calls[0] += 1
            value = original(info)
            return value + ('changed',) if calls[0] == 5 else value
        with patched(queue, '_stamp', changing):
            with self.assertRaises(queue.QueueError):
                self.send()
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])

    def test_copy_and_json_bounds(self):
        with patched(queue, 'MAX_FBX_BYTES', 2):
            with self.assertRaises(queue.QueueError):
                self.send()
        with patched(queue, 'MAX_JOBS', 1):
            # The failed unpublished folder still counts, so no unbounded retry
            # folders can be allocated. No existing assets are deleted for space.
            with self.assertRaises(queue.QueueError):
                self.send()
        with patched(queue, 'MAX_RECEIVERS', 1):
            with self.assertRaises(queue.QueueError):
                queue.Receiver('other', root=self.root)

    def test_invalid_receipt_does_not_allow_unaddressed_ack(self):
        job = self.send()
        write_json(self.job_path(job, 'receipt.json'), {'id': 'a' * 32})
        with self.assertRaises(queue.QueueError):
            queue.acknowledge(self.receiver.id, job['id'], self.root)
        self.assertTrue(os.path.isfile(job['fbx_path']))

    def test_root_and_ancestor_junction_or_symlink_rejected(self):
        target = os.path.join(self.temp, 'actual')
        os.mkdir(target)
        linked = os.path.join(self.temp, 'linked')
        with self.link(target, linked, directory=True):
            with self.assertRaises(queue.QueueError):
                queue.list_receivers(linked)
            with self.assertRaises(queue.QueueError):
                queue.Receiver('Maya', root=os.path.join(linked, 'nested'))

    def test_route_reparse_escape_is_not_advertised_or_written(self):
        route = os.path.join(self.root, 'routes', self.receiver.id)
        os.rmdir(route)
        outside = os.path.join(self.temp, 'outside')
        os.mkdir(outside)
        with self.link(outside, route, directory=True):
            self.assertEqual(queue.list_receivers(self.root), [])
            with self.assertRaises(queue.QueueError):
                self.send()
            self.assertEqual(os.listdir(outside), [])

    def test_job_folder_reparse_escape_is_not_read(self):
        job = self.send()
        folder = os.path.dirname(job['fbx_path'])
        moved = os.path.join(self.temp, 'outside-job')
        os.rename(folder, moved)
        with self.link(moved, folder, directory=True):
            self.assertEqual(queue.pending(self.receiver.id, self.root), [])
            with self.assertRaises(queue.QueueError):
                queue.acknowledge(self.receiver.id, job['id'], self.root)

    def test_source_symlink_not_copied(self):
        linked = os.path.join(self.temp, 'linked.fbx')
        with self.link(self.source, linked):
            with self.assertRaises(queue.QueueError):
                queue.publish(self.receiver.id, linked, 'take', 30, self.root)

    def test_asset_or_json_symlink_not_read(self):
        job = self.send()
        os.unlink(job['fbx_path'])
        with self.link(self.source, job['fbx_path']):
            self.assertEqual(queue.pending(self.receiver.id, self.root), [])
        path = self.job_path(job)
        os.unlink(path)
        with self.link(self.source, path):
            self.assertEqual(queue.pending(self.receiver.id, self.root), [])

    def test_hardlinked_asset_rejected(self):
        job = self.send()
        os.unlink(job['fbx_path'])
        if hasattr(os, 'link'):
            os.link(self.source, job['fbx_path'])
        elif os.name == 'nt':
            import ctypes
            call = ctypes.WinDLL('kernel32', use_last_error=True).CreateHardLinkW
            call.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]
            if not call(job['fbx_path'], self.source, None):
                self.skipTest('Hardlink creation unavailable')
        else:
            self.skipTest('No hardlink support')
        self.assertEqual(queue.pending(self.receiver.id, self.root), [])

    def test_local_paths_and_default_root(self):
        with self.assertRaises(queue.QueueError):
            queue.list_receivers('relative')
        with self.assertRaises(queue.QueueError):
            queue.list_receivers(os.path.join(self.temp, '..', 'queue'))
        if os.name == 'nt':
            for path in ('\\\\host\\share\\queue', '\\\\?\\C:\\queue', 'C:\\queue:stream',
                         'C:\\queue\\.. \\escape', 'C:\\queue\\NUL.fbx', 'C:\\queue.'):
                with self.assertRaises(queue.QueueError):
                    queue.list_receivers(path)
        original = os.environ.get('LOCALAPPDATA')
        try:
            os.environ['LOCALAPPDATA'] = self.temp
            receiver = queue.Receiver('default')
            self.assertEqual(receiver.root, os.path.join(self.temp, 'RGBMoCapMayaConnect'))
            receiver.close()
        finally:
            if original is None:
                os.environ.pop('LOCALAPPDATA', None)
            else:
                os.environ['LOCALAPPDATA'] = original

    def test_export_staging_cleanup_is_narrow(self):
        folder = queue.create_export_directory(self.root)
        with open(os.path.join(folder, 'motion.fbx'), 'wb') as stream:
            stream.write(self.payload)
        queue.remove_export_directory(folder, self.root)
        self.assertFalse(os.path.exists(folder))
        with self.assertRaises(queue.QueueError):
            queue.remove_export_directory(self.temp, self.root)
        folder = queue.create_export_directory(self.root)
        unexpected = os.path.join(folder, 'someone-elses-file')
        with open(unexpected, 'wb') as stream:
            stream.write(b'keep')
        with self.assertRaises(OSError):
            queue.remove_export_directory(folder, self.root)
        self.assertTrue(os.path.isfile(unexpected))


# The sender is intentionally Python 3 / PySide6 only; the transport above is
# the complete Maya Python 2 test subset. Do not import Qt on Maya Python 2.
ui = None
if sys.version_info[0] >= 3:
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QObject, QProcess, Signal
        from PySide6.QtWidgets import QApplication, QMainWindow
        from mocap import maya_connect_ui as ui
    except ImportError:
        pass


@unittest.skipIf(ui is None, 'Desktop Python with PySide6 required')
class SenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from pathlib import Path
        self.temp = tempfile.mkdtemp(prefix='maya-connect-sender-test-')
        self.previous_local = os.environ.get('LOCALAPPDATA')
        os.environ['LOCALAPPDATA'] = self.temp
        self.receiver = queue.Receiver('Maya test', 'test.ma')
        self.project = Path(self.temp) / 'project'
        self.project.mkdir()
        write_json(str(self.project / 'project.json'), {'pipeline': {'model': 'gvhmr'}})
        write_json(str(self.project / 'initial_mixamo.json'), {'fps': 24})
        self.source = self.project / 'saved.fbx'
        self.source.write_bytes(b'saved-source')
        self.warnings = []
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patched(ui.QMessageBox, 'warning', lambda *args: self.warnings.append(args[-1])))
        self.stack.enter_context(patched(ui, '_choose_receiver', lambda window, rows: rows[0]))

        class Worker(QObject):
            finished = Signal(int, QProcess.ExitStatus)
            errorOccurred = Signal(QProcess.ProcessError)

        class Text:
            def __init__(self):
                self.value = ''
            def setText(self, value):
                self.value = value
            def text(self):
                return self.value
            def append(self, value):
                self.value += value

        class Model:
            def currentData(self):
                return 'gvhmr'

        case = self
        class Window(ui.MayaConnectWorkspace, QMainWindow):
            def __init__(self):
                super().__init__()
                self.project, self.active_result = case.project, 'initial'
                self.busy = self.failed = self.cancelled = self.contact_saving = False
                self.character_process = self.process = None
                self.status, self.log, self.model_choice = Text(), Text(), Model()
                self.calls = []
                self._source_export_options = {'original': True}
            def selected_character(self):
                return None
            def current_export(self):
                return case.source
            def export_person_name(self, project):
                return '测试人物'
            def submit_fbx_exports(self, files):
                self.calls.append((files, dict(self._source_export_options)))
                self._motion_export_targets = [str(files[0][3])]
                self.current_stage = 'save_fbx'
                self.busy = True
                self.process = Worker(self)
                self.process.finished.connect(self.completed)
                self.process.errorOccurred.connect(self.errored)
            def completed(self, code, status):
                self.failed = self.failed or code != 0
                self.busy, self.process = False, None
            def errored(self, error):
                if error == QProcess.FailedToStart:
                    self.failed, self.busy, self.process = True, False, None
            def cancel_job(self):
                self.cancelled = True
        self.window = Window()

    def tearDown(self):
        operation = getattr(self.window, '_maya_connect_operation', None)
        if operation and operation is not True and not operation.done:
            operation.cancel()
            if operation.copy is not None:
                operation.copy.wait()
                operation.copy_finished()
            else:
                operation.finish('test cleanup')
        self.app.processEvents()
        self.window.deleteLater()
        self.app.processEvents()
        self.stack.close()
        if self.previous_local is None:
            os.environ.pop('LOCALAPPDATA', None)
        else:
            os.environ['LOCALAPPDATA'] = self.previous_local
        shutil.rmtree(self.temp)

    def start(self):
        self.window.send_to_maya()
        operation = self.window._maya_connect_operation
        self.assertIsInstance(operation, ui._SendOperation)
        return operation

    def export(self, operation, code=0, cancelled=False, output=True):
        if output:
            operation.target.write_bytes(b'exported-complete-fbx')
        self.window.cancelled = cancelled
        operation.worker.finished.emit(code, QProcess.NormalExit)
        if operation.copy is not None:
            operation.copy.wait()
            self.app.processEvents()

    def test_fixed_options_and_exact_process_success_before_queue(self):
        operation = self.start()
        options = self.window.calls[0][1]
        self.assertTrue(options['fbx_compatibility'])
        self.assertTrue(options['prepend_tpose'])
        self.assertEqual(options['fbx_rest_pose'], 't')
        self.assertEqual(options['fbx_profile'], 'generic')
        self.assertEqual(self.window._source_export_options, {'original': True})
        operation.target.write_bytes(b'not-yet-successful')
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.export(operation)
        jobs = queue.pending(self.receiver.id)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]['fps'], 24)
        self.assertIn('尚未确认导入', self.window.status.text())
        self.assertFalse(operation.target.exists())

    def use_native77(self, kind='initial'):
        self.window.model_choice.currentData = lambda: 'gemx'
        self.window.active_result = kind
        write_json(str(self.project / 'project.json'), {'pipeline': {'model': 'gemx'}, 'fps': 30})
        original = self.project / 'soma-result.json'
        write_json(str(original), {'version': 1, 'fps': 30, 'skeleton': 'soma-native77'})
        self.source = original if kind == 'initial' else self.project / 'soma-correction.json'
        if self.source != original:
            write_json(str(self.source), {'version': 1, 'generation': 'original'})

    def test_send_native77_uses_the_existing_compatible_t_pose_export(self):
        self.use_native77()
        operation = self.start()
        files, options = self.window.calls[0]
        self.assertEqual(files[0][2], self.project / 'soma-result.json')
        self.assertTrue(options['fbx_compatibility'])
        self.assertTrue(options['prepend_tpose'])
        self.assertEqual(options['fbx_rest_pose'], 't')
        self.assertEqual(options['fbx_profile'], 'generic')
        self.export(operation)
        jobs = queue.pending(self.receiver.id)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]['fps'], 30)

    def test_native77_correction_receipt_must_stay_current(self):
        self.use_native77('corrected_initial')
        operation = self.start()
        write_json(str(self.source), {'version': 1, 'generation': 'replacement'})
        self.export(operation)
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.assertIn('元数据', self.window.status.text())

    def test_native77_rejects_wrong_export_receipt(self):
        self.use_native77()
        self.source = self.project / 'different.fbx'
        self.source.write_bytes(b'unrelated')
        self.window.send_to_maya()
        self.assertEqual(self.window.calls, [])
        self.assertIn('回执', self.window.status.text())

    def test_failed_or_cancelled_export_never_delivers_even_with_output(self):
        operation = self.start()
        self.export(operation, code=1)
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.assertIsNone(self.window._maya_connect_operation)
        operation = self.start()
        self.export(operation, cancelled=True)
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.assertIn('取消', self.window.status.text())

    def test_missing_output_or_failed_start_never_delivers(self):
        operation = self.start()
        self.export(operation, output=False)
        self.assertEqual(queue.pending(self.receiver.id), [])
        operation = self.start()
        operation.worker.errorOccurred.emit(QProcess.FailedToStart)
        self.assertIsNone(self.window._maya_connect_operation)
        self.assertEqual(queue.pending(self.receiver.id), [])

    def test_receiver_vanishes_or_metadata_changes_no_delivery(self):
        operation = self.start()
        self.receiver.close()
        self.export(operation)
        self.assertIn('接收器', self.window.status.text())
        self.receiver = queue.Receiver('replacement')
        operation = self.start()
        write_json(str(self.project / 'initial_mixamo.json'), {'fps': 60})
        self.export(operation)
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.assertIn('元数据', self.window.status.text())

    def test_busy_and_unsupported_selection_rejected(self):
        self.window.busy = True
        self.window.send_to_maya()
        self.assertEqual(self.window.calls, [])
        self.window.busy = False
        self.window.selected_character = lambda: {'name': 'character'}
        self.window.send_to_maya()
        self.assertEqual(self.window.calls, [])
        self.window.selected_character = lambda: None
        for model in ('gemx', 'vidihand2'):
            self.window.model_choice.currentData = lambda: model
            self.window.send_to_maya()
            self.assertEqual(self.window.calls, [])

    def test_picker_cancel_and_changed_selection_do_not_export(self):
        with patched(ui, '_choose_receiver', lambda window, rows: None):
            self.window.send_to_maya()
        self.assertEqual(self.window.calls, [])
        self.assertIsNone(self.window._maya_connect_operation)
        def change(window, rows):
            window.active_result = 'refined'
            return rows[0]
        with patched(ui, '_choose_receiver', change):
            self.window.send_to_maya()
        self.assertEqual(self.window.calls, [])

    def test_copy_error_is_not_reported_as_success(self):
        operation = self.start()
        def fail(*args, **kwargs):
            raise IOError('test copy failure')
        with patched(queue, 'publish_cancellable', fail):
            self.export(operation)
        self.assertEqual(queue.pending(self.receiver.id), [])
        self.assertIn('发送到 Maya 失败', self.window.status.text())

    def test_cancel_never_kills_an_unrelated_worker(self):
        operation = self.start()
        other = QObject(self.window)
        self.window.process = other
        operation.cancel()
        self.assertFalse(self.window.cancelled)
        self.export(operation)
        self.assertEqual(queue.pending(self.receiver.id), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
