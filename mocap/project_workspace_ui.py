"""Switch cached model results inside one project without running inference."""
import json
from pathlib import Path
import numpy as np
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHeaderView,
    QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout)
from . import project_workspace as workspace
from .exmr_options import DEFAULTS as EXMR_DEFAULTS
from .local_choices import offered
from .theme import set_appearance_style, ui_px
from .project_storage import manifest
from .storage import atomic_json
from .video import select_preview
from .vggt_camera_opt import DEFAULT_ENABLED, enabled as vggt_opt_enabled

DEFAULTS = 'default_settings'
# Stored keys map to the editor controls. Checkboxes supply their own labels.
DEFAULT_SETTINGS = {
    'gvhmr_options': ('GVHMR', {
        'htd': ('htd_refine', None),
        'footmr': ('footmr_refine', None),
        'handflow': ('handflow_refine', None),
    }),
    'flow_options': ('FlowHMR', {
        'camera_interval': ('flow_sampling', '相机／采样'),
        'vggt_opt': ('flow_vggt_opt', None),
        'fast_sam': ('fast_sam', None),
        'sam_batch4': ('flow_batch4', None),
        'sam_gpu_crop': ('flow_gpu_crop', None),
        'sam_hand_stride4': ('flow_hand_stride4', None),
        'hamer': ('flow_hamer', None),
        'refine_camera_rotation': ('flowhmr_background', None),
    }),
    'exmr_options': ('ExMR', {
        'static_camera': ('exmr_camera', '相机'),
        'smoothing': ('exmr_smoothing', None),
        'refine_camera_rotation': ('exmr_background', None),
    }),
    'prompthmr_options': ('PromptHMR', {
        'camera': ('prompthmr_camera', '相机'),
        'interaction': ('prompthmr_interaction', None),
    }),
    'mamma_options': ('MAMMA', {
        'vggt_opt': ('mamma_vggt_opt', None),
    }),
    'correction': ('动作校正', {
        'mode': ('correction_mode', '校正模式'),
        'preset': ('correction_preset', '锁定强度'),
        'foot_lock': ('foot_lock', None),
        'hand_lock': ('hand_lock', None),
        'body_contact': ('body_contact', None),
    }),
    'processing_options': ('计算资源', {
        'resource_mode': ('compute_mode', '资源模式'),
    }),
}
PROJECT_DEFAULT_GROUPS = ('flow_options', 'exmr_options', 'prompthmr_options', 'mamma_options', 'correction')
BODY_DEFAULT_GROUPS = ('correction', 'processing_options')
DEFAULT_RESOURCE_MODE = 'auto'
# The HTD, FootMR and HandFlow models are optional downloads. Default them off
# so a fresh install with the body models alone can reconstruct immediately.
GVHMR_DEFAULTS = dict(htd=False, footmr=False, handflow=False)
FLOW_DEFAULTS = dict(camera_interval=0, vggt_opt=DEFAULT_ENABLED, fast_sam=True, sam_batch4=True, sam_gpu_crop=True,
                     sam_hand_stride4=True, hamer=False)


class DefaultSettingsDialog(QDialog):
    def __init__(self, parent, groups, *, reset):
        super().__init__(parent)
        self.setWindowTitle('恢复默认设置' if reset else '保存为默认设置')
        prompt = ('恢复软件内置的初始设置？' if reset else
                  '将这些选项保存为初始设置？')
        scope = ('下次打开视频或启动软件时生效，当前视频保留现有设置。')
        layout = QVBoxLayout(self)
        for text in (prompt, scope):
            label = QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)

        values = QTreeWidget()
        values.setHeaderLabels(('设置项', '内置值' if reset else '待保存值'))
        values.setAccessibleName('初始设置和取值')
        values.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        values.setRootIsDecorated(False)
        values.setItemsExpandable(False)
        set_appearance_style(values, 'QTreeWidget::item { padding: 0 8px; }')
        values.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        values.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for title, rows in groups:
            group = QTreeWidgetItem(values, [title])
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            for label, value in rows:
                QTreeWidgetItem(group, [label, value])
        values.expandAll()
        layout.addWidget(values, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        cancel.setFocus()
        area = parent.screen().availableGeometry()
        self.resize(min(ui_px(600), area.width() - 32), min(ui_px(560), area.height() - 64))


class ModelWorkspace:
    def selected_flow_options(self):
        return dict(camera_interval=self.flow_sampling.currentData(), vggt_opt=self.flow_vggt_opt.isChecked(),
                    fast_sam=self.fast_sam.isChecked(),
                    sam_batch4=self.flow_batch4.isChecked(), sam_gpu_crop=self.flow_gpu_crop.isChecked(),
                    sam_hand_stride4=self.flow_hand_stride4.isChecked(),hamer=self.flow_hamer.isChecked())

    def workspace_settings(self):
        return dict(result=self.active_result,correction=self.selected_correction_options(),
            mamma_options=self.mamma_options(),
            prompthmr_options=self.prompthmr_options(),
            flow_options=self.selected_flow_options(),
            exmr_options={'static_camera':self.exmr_camera.currentData(),'smoothing':'global' if self.exmr_smoothing.isChecked() else 'none'})

    def restore_workspace_settings(self,settings):
        from .motion_tools import result_options,has_handflow,result_kind
        gvhmr=not self.body_only and self.model_choice.currentData()=='gvhmr'
        kind=settings.get('result',result_kind(gvhmr,gvhmr,True,gvhmr))
        if self.body_only and kind not in workspace.BODY_RESULTS:
            raise ValueError(f'gvhmr-body 版不支持动作结果 {kind}。')
        for widget,value in ((self.htd_refine,result_options(kind)[0]),(self.footmr_refine,result_options(kind)[1]),
                             (self.handflow_refine,has_handflow(kind)),(self.motion_correction,kind.startswith('corrected_'))):
            widget.blockSignals(True);widget.setChecked(value);widget.blockSignals(False)
        self.restore_correction_options(settings.get('correction',{}))
        if not self.body_only:
            self.restore_workflow_options(settings)
        self.active_result=self.selected_result()
        if not self.body_only:
            self.restore_mamma_options(settings.get('mamma_options',{}))
            self.restore_prompthmr_options(settings.get('prompthmr_options',{}))

    def restore_workflow_options(self, settings):
        flow = {**FLOW_DEFAULTS, **settings.get('flow_options', {})}
        self.flow_hamer.setChecked(False)
        self.flow_sampling.setCurrentIndex(max(0, self.flow_sampling.findData(flow['camera_interval'])))
        self.flow_vggt_opt.setChecked(vggt_opt_enabled(flow))
        self.fast_sam.setChecked(flow['fast_sam'])
        self.flow_batch4.setChecked(flow['sam_batch4'])
        self.flow_gpu_crop.setChecked(flow['sam_gpu_crop'])
        self.flow_hand_stride4.setChecked(flow['sam_hand_stride4'])
        self.flow_hamer.setChecked(flow['hamer'])
        exmr = {**EXMR_DEFAULTS, **settings.get('exmr_options', {})}
        self.exmr_camera.setCurrentIndex(self.exmr_camera.findData(exmr['static_camera']))
        self.exmr_smoothing.setChecked(exmr['smoothing'] == 'global')

    def default_option_text(self, control, key, value):
        if isinstance(control, QComboBox):
            index = offered(control, value)
            return control.itemText(index) if index >= 0 else None
        if key == 'smoothing':
            if type(value) is not str or value not in ('global', 'none'):
                return None
            value = value == 'global'
        if type(value) is bool:
            return '开启' if value else '关闭'
        return None

    def default_setting_fields(self):
        return ({group: DEFAULT_SETTINGS[group] for group in BODY_DEFAULT_GROUPS}
                if self.body_only else DEFAULT_SETTINGS)

    def confirm_default_settings(self, settings, *, reset):
        groups = []
        for group, (title, fields) in self.default_setting_fields().items():
            rows = []
            for key, (name, label) in fields.items():
                control = getattr(self, name)
                value = self.default_option_text(control, key, settings[group][key])
                rows.append((label if label is not None else control.text(), value or '不可用'))
            groups.append((title, rows))
        if not self.body_only:
            groups.append(('面部跟踪', [(self.track_face.text(), '开启' if settings['track_face'] else '关闭')]))
        return DefaultSettingsDialog(self, groups, reset=reset).exec() == QDialog.DialogCode.Accepted

    def write_default_settings(self, value):
        from .resource_safety import path, read_settings, update
        if self.body_only:
            # Preserve full-edition preferences if the installation is later upgraded.
            saved = read_settings(path()).get(DEFAULTS)
            kept = {key: old for key, old in saved.items() if key not in BODY_DEFAULT_GROUPS} if isinstance(saved, dict) else {}
            value = {**kept, **(value or {})} or None
        update({DEFAULTS: value})

    def save_default_settings(self):
        settings = self.workspace_settings()
        settings['prompthmr_options']['camera'] = self.prompthmr_camera.currentData()
        if self._selected_tool == 'gvhmr':
            htd, footmr, handflow = (control.isChecked() for control in
                                     (self.htd_refine, self.footmr_refine, self.handflow_refine))
        else:
            htd, footmr, _, handflow = self._tool_refinement.get('gvhmr', (True, True, True, True))
        settings['gvhmr_options'] = dict(htd=htd, footmr=footmr, handflow=handflow)
        camera_background = self.camera_tools.background_options()
        settings['flow_options']['refine_camera_rotation'] = camera_background['flowhmr']
        settings['exmr_options']['refine_camera_rotation'] = camera_background['exmr']
        settings['processing_options'] = {'resource_mode': self.compute_mode.currentData()}
        value = {group: {key: settings[group][key] for key in fields}
                 for group, (_, fields) in self.default_setting_fields().items()}
        if not self.body_only:
            value['track_face'] = self.track_face.isChecked()
        if not self.confirm_default_settings(value, reset=False):
            return
        try:
            self.write_default_settings(value)
        except (OSError, ValueError) as error:
            self.status.setText('未能保存默认设置。请查看控制台。')
            self.log.append('Cannot save default settings: ' + str(error))
            return
        self.status.setText('已保存新视频的默认设置。')
        self.log.append('Default settings saved. New videos, the next start and models a project has no settings for use them.')

    def reset_default_settings(self):
        from .correction_settings import correction_options
        from .prompthmr_pipeline import options as prompthmr_options

        built_in = dict(gvhmr_options=GVHMR_DEFAULTS,
                        flow_options={**FLOW_DEFAULTS, 'refine_camera_rotation': False},
                        exmr_options={**EXMR_DEFAULTS, 'refine_camera_rotation': False},
                        mamma_options={'vggt_opt': DEFAULT_ENABLED},
                        prompthmr_options={'camera': 'static', **prompthmr_options({})},
                        correction=correction_options(), track_face=False,
                        processing_options={'resource_mode': DEFAULT_RESOURCE_MODE})
        if not self.confirm_default_settings(built_in, reset=True):
            return
        try:
            self.write_default_settings(None)
        except (OSError, ValueError) as error:
            self.status.setText('未能恢复默认设置。请查看控制台。')
            self.log.append('Cannot reset default settings: ' + str(error))
            return
        self._reset_starting_settings = True
        self.status.setText('已恢复新视频的默认设置。')
        self.log.append('Default settings reset. New videos and the next start use the built-in settings.')

    def default_groups(self):
        """Saved defaults by group, only values that pass their check, plus Track Face; None when nothing is saved."""
        from .local_choices import saved
        start = saved(DEFAULTS)
        if not isinstance(start, dict):
            return None
        groups = {}
        for group, (_, fields) in self.default_setting_fields().items():
            values = start.get(group)
            groups[group] = {}
            if isinstance(values, dict):
                for key, (name, _) in fields.items():
                    if key in values and self.default_option_text(getattr(self, name), key, values[key]) is not None:
                        groups[group][key] = values[key]
        return dict(groups,track_face=not self.body_only and start.get('track_face') is True)

    def with_default_groups(self, settings, model):
        defaults = self.default_groups()
        if defaults is None:
            return settings
        # Saved project groups and preview selections take precedence.
        settings = {**settings, **{group: defaults[group] for group in PROJECT_DEFAULT_GROUPS
                                   if group in defaults and not isinstance(settings.get(group), dict)}}
        if model == 'gvhmr' and 'result' not in settings and defaults.get('gvhmr_options'):
            from .motion_tools import result_kind
            options = {**GVHMR_DEFAULTS, **defaults['gvhmr_options']}
            settings['result'] = result_kind(options['htd'], options['footmr'], True, options['handflow'])
        return settings

    def saved_track_face(self,view):
        if self.body_only:return False
        # A new project's view is empty until the app first saves it.
        if 'track_face' in view:return view['track_face']
        defaults=self.default_groups()
        return defaults is not None and defaults['track_face']

    def apply_default_settings(self):
        # New work. A missing or unusable value keeps restore_workspace_settings' built-in value for that setting.
        defaults=self.default_groups()
        reset = self._reset_starting_settings
        self._reset_starting_settings = False
        if self.body_only:
            if defaults is not None or reset:
                mode = (defaults or {}).get('processing_options', {}).get('resource_mode', DEFAULT_RESOURCE_MODE)
                self.compute_mode.setCurrentIndex(self.compute_mode.findData(mode))
            if defaults is not None:
                self.restore_correction_options({**self.selected_correction_options(), **defaults['correction']})
            return
        if defaults is None:
            if reset:
                # These settings otherwise carry over between clips in the same session.
                self.compute_mode.setCurrentIndex(self.compute_mode.findData(DEFAULT_RESOURCE_MODE))
                self.camera_tools.restore_background({})
                self._tool_refinement['gvhmr'] = (GVHMR_DEFAULTS['htd'], GVHMR_DEFAULTS['footmr'],
                                                  True, GVHMR_DEFAULTS['handflow'])
                self.restore_prompthmr_options({'people': self.prompthmr_people.value()})
                self.mamma_vggt_opt.setChecked(DEFAULT_ENABLED)
                self.restore_track_face(False)
            return
        from .motion_tools import result_kind

        mode = defaults['processing_options'].get('resource_mode', DEFAULT_RESOURCE_MODE)
        self.compute_mode.setCurrentIndex(self.compute_mode.findData(mode))
        self.camera_tools.restore_background({
            'flowhmr': defaults['flow_options'].get('refine_camera_rotation', False),
            'exmr': defaults['exmr_options'].get('refine_camera_rotation', False),
        })
        options = {**GVHMR_DEFAULTS, **defaults['gvhmr_options']}
        self._tool_refinement['gvhmr'] = (options['htd'], options['footmr'], True, options['handflow'])
        settings = self.workspace_settings()
        if self._selected_tool == 'gvhmr':
            settings['result'] = result_kind(options['htd'], options['footmr'],
                                             self.motion_correction.isChecked(), options['handflow'])
        for group in PROJECT_DEFAULT_GROUPS:
            fields = DEFAULT_SETTINGS[group][1]
            settings[group] = {**{key: value for key, value in settings[group].items() if key not in fields},
                               **defaults[group]}
        try:self.restore_workspace_settings(settings)
        except (OSError,ValueError,KeyError,TypeError) as error:self.log.append('Default settings not applied: '+str(error))
        self.restore_track_face(defaults['track_face'])

    def workspace_view(self):
        from .video import frame_time
        info=self.info or {'fps':30.}
        return dict(track_face=self.track_face.isChecked(),
            camera_background=self.camera_tools.background_options(),source_time=self.source_offset+frame_time(info,self.slider.value()),
            trim_time=[self.source_offset+frame_time(info,index) for index in (self.slider.clip_in,self.slider.clip_out)],
            camera={**{key:np.asarray(getattr(self.motion_view,key)).tolist()
                    for key in ('yaw','pitch','distance','pan','scene_center')},'target':self.motion_view.target().tolist()})

    def remember_workspace_model(self):
        root=self.workspace_root
        if root is None:return
        if self.project is not None:
            state=manifest(self.project)
            state.setdefault('pipeline',{})['result']=self.active_result
            settings=self.workspace_settings()
            for key in ('correction','flow_options','exmr_options','prompthmr_options'):state[key]=settings[key]
            atomic_json(self.project/'project.json',state)
            saved=workspace.set_active(root,state['pipeline']['model'],self.project,self.workspace_view())
            model=state['pipeline']['model']
        else:
            model=self._selected_tool
            saved=workspace.set_active(root,model,view=self.workspace_view())
        saved['models'][model]['settings']=self.workspace_settings()
        if self.mamma_inputs:
            saved['mamma_inputs']=self.mamma_inputs
            saved['mamma_active_camera']=self.mamma_active_camera
        atomic_json(root/'project.json',saved)

    def restore_workspace_view(self,view):
        self.camera_tools.restore_background(view.get('camera_background',{}))
        if self.info:
            from .video import frame_at_time
            times=view.get('trim_time')
            if times:
                first=max(0,frame_at_time(self.info,times[0]-self.source_offset))
                end=min(self.slider.maximum()+1,frame_at_time(self.info,times[1]-self.source_offset))
                if first<end:self.slider.set_clip(first,end)
            frame=frame_at_time(self.info,view.get('source_time',self.source_offset)-self.source_offset)
            self.slider.setValue(max(0,min(self.slider.maximum(),frame)))
            self.seek(self.slider.value())
        if view.get('camera'):
            self._workspace_camera=view['camera']
            self.restore_workspace_camera()

    def restore_workspace_camera(self,consume=False):
        camera=getattr(self,'_workspace_camera',None)
        if not camera:return
        for key,value in camera.items():
            if key=='target':continue
            setattr(self.motion_view,key,np.asarray(value,float) if key in ('pan','scene_center') else float(value))
        if 'target' in camera:self.motion_view.pan+=np.asarray(camera['target'])-self.motion_view.target()
        self.motion_view.auto_fit=False
        self.motion_view.update()
        if consume and (self.people_root is None or self.scene_data is not None):self._workspace_camera=None

    def open_workspace(self,root):
        try:
            root=Path(root).resolve()
            if self.body_only:
                workspace.require_body_project(root)
            state=workspace.read(root)
            workspace.model_project(root,state['active_model'],state)
            if self.workspace_root is not None and self.workspace_root!=root and not self.busy:
                self.remember_workspace_model()
            if self.workspace_root != root:
                self.clear_first_person_calibration()
            self.clear_mamma_inputs()
            self.workspace_root=root
            self._workspace_camera=None
            if not self.switch_workspace_model(state['active_model'],opening=True):
                return False
            self.restore_track_face(self.saved_track_face(state.get('view',{})))
            from .recent_projects import record
            record(root)
            return True
        except (OSError,ValueError,KeyError) as error:
            self.status.setText('无法打开项目：'+str(error));return False

    def switch_workspace_model(self,model,opening=False,*,fps_mode=None):
        root=self.workspace_root
        try:
            if self.body_only:
                if model != 'gvhmr':
                    raise ValueError('gvhmr-body 版仅支持 GVHMR。')
                if not opening:
                    workspace.require_body_project(root)
            state=workspace.read(root)
            if not opening:
                view=self.workspace_view()
                self.remember_workspace_model()
                state=workspace.read(root)
            else:view=state.get('models',{}).get(model,{}).get('view',state.get('view',{}))
            entry=state.get('models',{}).get(model,{})
            mode=fps_mode or entry.get('fps_mode','default')
            target=workspace.model_project(root,model,state,fps_mode=mode)
            trim=view.get('trim_time')
            if fps_mode is not None and trim:
                from .people_store import root_for
                data=manifest(root_for(target)) if (target/'project.json').is_file() else None
                if data is None or max(abs(data['start']-trim[0]),abs(data['end']-trim[1]))>0.5/data['fps']+1e-6:
                    target=workspace.matching_timing_project(root,model,mode,trim)
            self.stop_playback()
            self._workspace_pending_view=view
            self._workspace_loading=True
            try:
                if (target/'project.json').is_file():
                    if not self.load_project(target):
                        return False
                else:
                    self.clear_preview();self.reset_people();self.project=None
                    self.video_view.set_observations({})
                    self.model_choice.blockSignals(True)
                    self.model_choice.setCurrentIndex(self.model_choice.findData(model))
                    self.model_choice.blockSignals(False)
                    self.select_model()
                    settings = state.get('models', {}).get(model, {}).get('settings', {})
                    self.restore_workspace_settings(self.with_default_groups(settings, model))
                    if fps_mode is not None or mode=='original':
                        self.open_workspace_video(state, prefer_source=True)
                    elif opening or (model=='mamma' and state.get('mamma_inputs') and not self.mamma_inputs):
                        self.open_workspace_video(state)
                    self.set_motion_fps(mode)
                    timing='（源帧率）' if mode=='original' else ''
                    self.status.setText('MAMMA 输入已加载。请先在模型管理器准备运行环境和模型，再重建 3D 动作。' if model=='mamma' else
                        f'{self.model_choice.currentText()} 未找到匹配的已保存动作{timing}。请重建 3D 动作。')
            finally:self._workspace_loading=False
            workspace.set_active(root,model,target if (target/'project.json').is_file() else None,view,fps_mode=mode)
            self.restore_workspace_view(view)
            self.set_workspace_title(root.name)
            self.update_readiness()
            return True
        except (OSError,ValueError,KeyError) as error:
            self.model_choice.blockSignals(True)
            self.model_choice.setCurrentIndex(self.model_choice.findData(self._selected_tool))
            self.model_choice.blockSignals(False)
            self.status.setText('无法切换模型：'+str(error));return False

    def open_workspace_video(self,state,*,prefer_source=False):
        self._rife_source_fps = float(state.get('source', {}).get('fps') or 0)
        self.rife_interpolation.setChecked(False)
        self.video_path=workspace.media_path(self.workspace_root,state)
        self.video_readable=False
        if self.model_choice.currentData()=='mamma' and state.get('mamma_inputs'):
            view=state.get('models',{}).get('mamma',{}).get('view',state.get('view',{}))
            self.restore_mamma_project_inputs(state,self.workspace_root,view)
            return
        relative=state.get('reference')
        reference=workspace.child(self.workspace_root,relative) if relative else None
        if prefer_source and self.video_path.is_file():
            reference=None
        self._workspace_video_reference=bool(reference and (reference/'project.json').is_file() and (reference/'input.mp4').is_file())
        if self._workspace_video_reference:
            data=manifest(reference);fps=data['fps']
            self.info={'fps':fps,'frames':data['frames'],'duration':data['frames']/fps}
            self.source_offset,self.source_end=data['start'],data['end']
            self.slider.set_media(fps);self.slider.setRange(0,data['frames']-1);self.slider.reset_trim()
            self.video_view.open(select_preview(reference),(data['width'],data['height']))
            self.filename.setText(self.workspace_root.name+' · 所选模型没有已保存的动作')
            self.fps_label.setText(f'源视频 {fps:.2f} 帧/秒')
        else:
            self.info=None;self.source_offset=float(state.get('time_offset',0.))
            self.source_end=self.source_offset+state['source']['duration']
            self.video_view.open(self.video_path)

    def workspace_project_loaded(self,project,state):
        root=workspace.root_for(project,state)
        self.workspace_root=root
        self._workspace_video_reference=root is not None
        if root is not None:
            workspace.set_active(root,state['pipeline']['model'],project)
