"""Receipt-driven desktop edition checks; no real media, inference or export workers."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from mocap import paths, project_workspace, resource_safety
from mocap.gui import MainWindow, ModelsDialog
from mocap.install_profile import GVHMR_BODY, installed_profile
from mocap.motion_tools import MOTION_TOOLS

APP = QApplication.instance() or QApplication([])


class BodyEditionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.receipt = self.root / 'SETUP_RECEIPT.json'
        self.receipt.write_text(json.dumps({'profile': GVHMR_BODY}), encoding='utf-8-sig')
        for override in (patch.object(paths, 'ROOT', self.root), patch.object(paths, 'HOME', self.root / 'data'),
                         patch('mocap.gui.PROJECTS', self.root / 'projects')):
            override.start()
            self.addCleanup(override.stop)
        self.defaults = dict(gvhmr_options=dict(htd=True, footmr=True, handflow=True),
                             track_face=True, correction=dict(body_contact=True),
                             processing_options=dict(resource_mode='low_memory'))
        resource_safety.update({'motion_model': 'flowhmr', 'default_settings': self.defaults})

    def window(self):
        window = MainWindow()
        def close():
            window.close()
            window.deleteLater()
            APP.processEvents()
        self.addCleanup(close)
        return window

    def write_project(self, folder, state):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'project.json'
        path.write_text(json.dumps(state), encoding='utf-8')
        return path

    def workspace(self, name, **extra):
        root = self.root / name
        self.write_project(root, dict(workspace_version=2, active_model='gvhmr',
            models={}, view={}, source=dict(path=str(self.root/'clip.mp4'), duration=2, fps=30), **extra))
        return root

    def test_profile_only_from_explicit_install_root_receipt(self):
        self.assertEqual(installed_profile(), GVHMR_BODY)
        self.receipt.unlink()
        (paths.HOME / self.receipt.name).write_text('{"profile":"gvhmr-body"}', encoding='utf-8')
        self.assertEqual(installed_profile(), 'full')
        for raw in (b'not json', b'[]', b'null', b'\xff', b'{"profile":"full"}',
                    b'{"profile":"GVHMR-BODY"}', b'{"runtimes":{"shared":{"profile":"gvhmr-body"}}}'):
            with self.subTest(raw=raw):
                self.receipt.write_bytes(raw)
                self.assertEqual(installed_profile(), 'full')

    def test_full_and_legacy_preference_and_addons_remain_available(self):
        for receipt in ({}, {'profile':'full'}):
            resource_safety.update({'motion_model': 'flowhmr'})
            self.receipt.write_text(json.dumps(receipt), encoding='utf-8')
            window = self.window()
            self.assertEqual(window.model_choice.currentData(), 'flowhmr')
            self.assertEqual(window.model_choice.count(), len(MOTION_TOOLS))
            window.model_choice.setCurrentIndex(window.model_choice.findData('gvhmr'))
            self.assertEqual(window.selected_result(), 'corrected_handflow_footmr_refined')
            self.assertFalse(window.analyze_button.isHidden())
            self.assertNotIn(GVHMR_BODY, window.windowTitle())

    def test_body_defaults_ui_and_model_manager(self):
        window = self.window()
        self.assertIn(GVHMR_BODY, window.windowTitle())
        self.assertEqual(window.model_choice.count(), 1)
        self.assertEqual(window.model_choice.currentData(), 'gvhmr')
        self.assertFalse(window.model_choice.isEnabled())
        for control in (window.htd_refine, window.footmr_refine, window.handflow_refine, window.track_face):
            self.assertTrue(control.isHidden())
            self.assertFalse(control.isChecked())
        self.assertTrue(window.analyze_button.isHidden())
        self.assertEqual(window.people_tracker.findData('sam31'), -1)
        self.assertEqual(window.stream_target.findText('Unreal Live Link'), -1)
        self.assertFalse(window.rife_interpolation.isChecked())
        self.assertEqual(window.active_result, 'corrected_initial')
        self.assertTrue(window.body_contact.isChecked())
        self.assertEqual(window.compute_mode.currentData(), 'low_memory')
        self.assertEqual(resource_safety.read_settings(resource_safety.path())['motion_model'], 'flowhmr')
        dialog = ModelsDialog(window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.tab_bar.tabData(i) for i in range(dialog.tab_bar.count())], ['installed', 'gvhmr'])
        self.assertEqual({model.key for model in dialog.models},
                         {'yolo', 'hmr2', 'vitpose', 'gvhmr', 'smplx', 'person_reid', 'rife49'})
        self.assertNotIn('rife49', {model.key for model in dialog.pending_downloads()})
        with patch.object(window, 'confirm_default_settings', return_value=True) as confirm:
            window.save_default_settings()
            self.assertEqual(set(confirm.call_args.args[0]), {'correction', 'processing_options'})
            window.reset_default_settings()
        saved = resource_safety.read_settings(resource_safety.path())['default_settings']
        self.assertEqual(saved, {k: v for k, v in self.defaults.items() if k not in ('correction', 'processing_options')})

    def test_body_job_arguments_leave_preview_contact_and_maya_enabled(self):
        clip = self.root / 'clip.mp4'
        clip.write_bytes(b'fixture, never decoded')
        window = self.window()
        with patch.object(window.video_view, 'open'):
            window.load_video(clip)
        self.assertEqual(window.selected_result(), 'corrected_initial')
        window.info = dict(duration=2, fps=30, frames=60)
        window.video_readable = True
        with patch('mocap.gui.missing', return_value=[]), patch.object(window, 'processing_range', return_value=(0, 2)), \
             patch.object(window, 'start_jobs') as dispatch:
            window.run_analysis()
            dispatch.assert_not_called()
            window.run_full()
            jobs = dispatch.call_args.args[0]
            self.assertEqual([stage for stage, _ in jobs], ['prepare','track','gvhmr','correct','export'])
            prepare = jobs[0][1]
            self.assertEqual(prepare[prepare.index('--motion-tool')+1], 'gvhmr')
            self.assertEqual(prepare[prepare.index('--result')+1], 'corrected_initial')
            self.assertEqual(prepare[prepare.index('--body-contact')+1], '1')
            self.assertTrue(prepare[prepare.index('--project')+1].endswith('_gvhmr-body_project'))
            self.assertNotIn('--rife-interpolation', prepare)
            window.motion_correction.setChecked(False)
            window.run_full()
            self.assertEqual([stage for stage, _ in dispatch.call_args.args[0]], ['prepare','track','gvhmr','export'])
        with patch.object(window, 'source_export_available', return_value=True), \
             patch.object(window, 'preview_preparation_available', return_value=True):
            window.update_readiness()
        self.assertTrue(window.export_action.isEnabled())
        self.assertTrue(window.mesh_button.isEnabled())
        self.assertTrue(window.send_maya_action.isEnabled())

    def test_rejects_saved_dependency_before_switching_or_writing(self):
        window = self.window()
        current = self.workspace('current')
        with patch.object(window.video_view, 'open'):
            self.assertTrue(window.open_workspace(current))
        self.assertIn(GVHMR_BODY, window.windowTitle())
        self.assertEqual(window.active_result, 'corrected_initial')
        candidates = []
        for name, feature in (('model', 'flowhmr'), ('settings', 'handflow_initial'),
                              ('take', 'footmr_initial'), ('nested', 'refined'), ('face', '面部跟踪')):
            root = self.workspace(name)
            state = project_workspace.read(root)
            if name == 'model':
                state['models']['flowhmr'] = {}
            elif name == 'settings':
                state['models']['gvhmr'] = {'settings': {'result': feature}}
            elif name == 'take':
                state['models']['gvhmr'] = {'original_active': 'gvhmr/original/clip'}
                self.write_project(root / 'gvhmr/original/clip', dict(pipeline=dict(model='gvhmr', result=feature)))
            elif name == 'nested':
                group = root / 'gvhmr'
                self.write_project(group, dict(pipeline=dict(model='gvhmr'), workspace_root='..'))
                (group / 'people.json').write_text(json.dumps(dict(people=[dict(preview='actor', takes=[dict(project='actor/take')])])), encoding='utf-8')
                self.write_project(group / 'actor/take', dict(pipeline=dict(model='gvhmr', result=feature)))
            elif name == 'face':
                state['view']['track_face'] = True
            self.write_project(root, state)
            candidates.append((root, feature))
        original = (current/'project.json').read_bytes()
        with patch.object(window, 'remember_workspace_model') as remember, patch.object(window, 'stop_playback') as stop, \
             patch.object(window, 'clear_preview') as clear:
            for root, feature in candidates:
                with self.subTest(feature=feature):
                    before = {file: file.read_bytes() for file in root.rglob('*.json')}
                    self.assertFalse(window.load_project(root))
                    self.assertIn(feature, window.status.text())
                    self.assertIn(GVHMR_BODY, window.status.text())
                    self.assertEqual(window.workspace_root, current)
                    self.assertEqual(before, {file: file.read_bytes() for file in before})
            child = candidates[2][0] / 'gvhmr/original/clip'
            self.assertFalse(window.load_project(child))
            self.assertIn('footmr_initial', window.status.text())
            for mocked in (remember, stop, clear):
                mocked.assert_not_called()
        self.assertEqual((current/'project.json').read_bytes(), original)


class GemxEditionTest(unittest.TestCase):
    """A Team GEM-X install opens as the GEM-X edition: only GEM-X, GEM-X default."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for override in (patch.object(paths, 'ROOT', self.root), patch.object(paths, 'HOME', self.root / 'data'),
                         patch('mocap.gui.PROJECTS', self.root / 'projects')):
            override.start()
            self.addCleanup(override.stop)
        resource_safety.update({'motion_model': 'flowhmr', 'default_settings': None})

    def test_owner_record_marks_gemx_even_with_stale_body_receipt(self):
        (self.root / 'SETUP_RECEIPT.json').write_text(json.dumps({'profile': GVHMR_BODY}), encoding='utf-8-sig')
        self.assertEqual(installed_profile(), GVHMR_BODY)
        (self.root / '.rgbmocap-team-gemx-owner.json').write_text('{"kind":"team-gemx-owner"}', encoding='utf-8')
        self.assertEqual(installed_profile(), 'gemx-body')
        (self.root / 'SETUP_RECEIPT.json').write_text(json.dumps({'profile': 'gemx-body'}), encoding='utf-8')
        (self.root / '.rgbmocap-team-gemx-owner.json').unlink()
        self.assertEqual(installed_profile(), 'gemx-body')

    def test_gemx_edition_selects_gemx_only_and_does_not_hide_the_models(self):
        (self.root / 'SETUP_RECEIPT.json').write_text(json.dumps({'profile': 'gemx-body'}), encoding='utf-8-sig')
        from mocap.model_manager import workflow_catalog
        from mocap.local_choices import start_model
        self.assertEqual(start_model(gemx_only=True), 'gemx')
        self.assertEqual(list(workflow_catalog(gemx_only=True)), ['gemx'])
        window = MainWindow()
        def close():
            window.close()
            window.deleteLater()
            APP.processEvents()
        self.addCleanup(close)
        self.assertTrue(window.gemx_only)
        self.assertFalse(window.body_only)
        choices = [window.model_choice.itemData(i) for i in range(window.model_choice.count())]
        self.assertEqual(choices, ['gemx'])
        self.assertEqual(window.model_choice.currentData(), 'gemx')
        self.assertIn('gemx-body', window.windowTitle())
        self.assertEqual(window.models_group.title(), 'GEM-X 模型文件')
        self.assertTrue(window.track_face.isHidden())
        dialog = ModelsDialog(window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(list(dialog.catalog), ['gemx'])
        self.assertIn('gemx-body', dialog.windowTitle())


if __name__ == '__main__':
    unittest.main()
