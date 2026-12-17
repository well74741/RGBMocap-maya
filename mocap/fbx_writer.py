"""Small original binary FBX 7.4 skeleton/animation writer.

No SDK, Blender runtime, third-party implementation or body data is embedded.
Node defaults carry the registered rest pose; PreRotation carries its axes.
Humanoid takes animate Hips translation. Tracked joint hierarchies can also
animate local translations. End markers preserve terminal lengths.
"""
import struct
import warnings
import zlib
import numpy as np
from scipy.spatial.transform import Rotation
from .export_options import FBX_A_POSE_DEGREES
from .source_bvh import continuous_angles

TICKS = 46186158000

# FBX SDK property templates Maya expects in Definitions (defaults only).
_FBX_TEMPLATES = {
    'FbxNode': (
    ('QuaternionInterpolate', 'enum', '', '', 0),
    ('RotationOffset', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('RotationPivot', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('ScalingOffset', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('ScalingPivot', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('TranslationActive', 'bool', '', '', 0),
    ('TranslationMin', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('TranslationMax', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('TranslationMinX', 'bool', '', '', 0),
    ('TranslationMinY', 'bool', '', '', 0),
    ('TranslationMinZ', 'bool', '', '', 0),
    ('TranslationMaxX', 'bool', '', '', 0),
    ('TranslationMaxY', 'bool', '', '', 0),
    ('TranslationMaxZ', 'bool', '', '', 0),
    ('RotationOrder', 'enum', '', '', 0),
    ('RotationSpaceForLimitOnly', 'bool', '', '', 0),
    ('RotationStiffnessX', 'double', 'Number', '', 0.0),
    ('RotationStiffnessY', 'double', 'Number', '', 0.0),
    ('RotationStiffnessZ', 'double', 'Number', '', 0.0),
    ('AxisLen', 'double', 'Number', '', 10.0),
    ('PreRotation', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('PostRotation', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('RotationActive', 'bool', '', '', 0),
    ('RotationMin', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('RotationMax', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('RotationMinX', 'bool', '', '', 0),
    ('RotationMinY', 'bool', '', '', 0),
    ('RotationMinZ', 'bool', '', '', 0),
    ('RotationMaxX', 'bool', '', '', 0),
    ('RotationMaxY', 'bool', '', '', 0),
    ('RotationMaxZ', 'bool', '', '', 0),
    ('InheritType', 'enum', '', '', 0),
    ('ScalingActive', 'bool', '', '', 0),
    ('ScalingMin', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('ScalingMax', 'Vector3D', 'Vector', '', 1.0, 1.0, 1.0),
    ('ScalingMinX', 'bool', '', '', 0),
    ('ScalingMinY', 'bool', '', '', 0),
    ('ScalingMinZ', 'bool', '', '', 0),
    ('ScalingMaxX', 'bool', '', '', 0),
    ('ScalingMaxY', 'bool', '', '', 0),
    ('ScalingMaxZ', 'bool', '', '', 0),
    ('GeometricTranslation', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('GeometricRotation', 'Vector3D', 'Vector', '', 0.0, 0.0, 0.0),
    ('GeometricScaling', 'Vector3D', 'Vector', '', 1.0, 1.0, 1.0),
    ('MinDampRangeX', 'double', 'Number', '', 0.0),
    ('MinDampRangeY', 'double', 'Number', '', 0.0),
    ('MinDampRangeZ', 'double', 'Number', '', 0.0),
    ('MaxDampRangeX', 'double', 'Number', '', 0.0),
    ('MaxDampRangeY', 'double', 'Number', '', 0.0),
    ('MaxDampRangeZ', 'double', 'Number', '', 0.0),
    ('MinDampStrengthX', 'double', 'Number', '', 0.0),
    ('MinDampStrengthY', 'double', 'Number', '', 0.0),
    ('MinDampStrengthZ', 'double', 'Number', '', 0.0),
    ('MaxDampStrengthX', 'double', 'Number', '', 0.0),
    ('MaxDampStrengthY', 'double', 'Number', '', 0.0),
    ('MaxDampStrengthZ', 'double', 'Number', '', 0.0),
    ('PreferedAngleX', 'double', 'Number', '', 0.0),
    ('PreferedAngleY', 'double', 'Number', '', 0.0),
    ('PreferedAngleZ', 'double', 'Number', '', 0.0),
    ('LookAtProperty', 'object', '', ''),
    ('UpVectorProperty', 'object', '', ''),
    ('Show', 'bool', '', '', 1),
    ('NegativePercentShapeSupport', 'bool', '', '', 1),
    ('DefaultAttributeIndex', 'int', 'Integer', '', -1),
    ('Freeze', 'bool', '', '', 0),
    ('LODBox', 'bool', '', '', 0),
    ('Lcl Translation', 'Lcl Translation', '', 'A', 0.0, 0.0, 0.0),
    ('Lcl Rotation', 'Lcl Rotation', '', 'A', 0.0, 0.0, 0.0),
    ('Lcl Scaling', 'Lcl Scaling', '', 'A', 1.0, 1.0, 1.0),
    ('Visibility', 'Visibility', '', 'A', 1.0),
    ('Visibility Inheritance', 'Visibility Inheritance', '', '', 1),
),
    'FbxAnimStack': (
    ('Description', 'KString', '', '', ''),
    ('LocalStart', 'KTime', 'Time', '', 0),
    ('LocalStop', 'KTime', 'Time', '', 0),
    ('ReferenceStart', 'KTime', 'Time', '', 0),
    ('ReferenceStop', 'KTime', 'Time', '', 0),
),
    'FbxAnimLayer': (
    ('Weight', 'Number', '', 'A', 100.0),
    ('Mute', 'bool', '', '', 0),
    ('Solo', 'bool', '', '', 0),
    ('Lock', 'bool', '', '', 0),
    ('Color', 'ColorRGB', 'Color', '', 0.8, 0.8, 0.8),
    ('BlendMode', 'enum', '', '', 0),
    ('RotationAccumulationMode', 'enum', '', '', 0),
    ('ScaleAccumulationMode', 'enum', '', '', 0),
    ('BlendModeBypass', 'ULongLong', '', '', 0),
),
    'FbxAnimCurveNode': (
    ('d', 'Compound', '', ''),
),
}
_FBX_TIME_MODES = {24.: 11, 25.: 10, 30.: 6, 48.: 5, 50.: 4, 60.: 3, 100.: 2, 120.: 1}


def node(name, *props, children=()):
    return name, props, children


def prop(name, kind, *values, flags=''):
    subtype={'int':'Integer','double':'Number'}.get(kind,'')
    if kind in ('int','enum','bool'):values=tuple(np.int32(v) for v in values)
    return node('P', name, kind, subtype, flags, *values)


def properties(*items):
    return node('Properties70', children=items)


def _property(value):
    if isinstance(value, str):
        raw=value.encode('utf-8'); return b'S'+struct.pack('<I',len(raw))+raw
    if isinstance(value, (bytes, bytearray)):
        raw=bytes(value); return b'S'+struct.pack('<I',len(raw))+raw
    if isinstance(value, (bool, np.bool_)):
        return b'C'+struct.pack('<?',value)
    if isinstance(value,np.int32):
        return b'I'+struct.pack('<i',value)
    if isinstance(value, (int, np.integer)):
        return b'L'+struct.pack('<q',value)
    if isinstance(value, (float, np.floating)):
        return b'D'+struct.pack('<d',value)
    value=np.ascontiguousarray(value)
    codes={np.dtype('int64'):b'l',np.dtype('int32'):b'i',np.dtype('float64'):b'd',np.dtype('float32'):b'f'}
    if value.dtype not in codes:raise ValueError('Unsupported FBX array')
    raw=zlib.compress(value.tobytes(),1)
    return codes[value.dtype]+struct.pack('<III',value.size,1,len(raw))+raw


def _element(out, item):
    name, props, children=item; name=name.encode('ascii')
    start=out.tell();out.write(b'\0'*13+name)
    prop_start=out.tell()
    for value in props:out.write(_property(value))
    prop_size=out.tell()-prop_start
    for child in children:_element(out,child)
    if children:out.write(b'\0'*13)
    end=out.tell()
    if end>=2**32:raise ValueError('FBX exceeds the 4 GiB format limit; split the clip')
    out.seek(start);out.write(struct.pack('<IIIB',end,len(props),prop_size,len(name)));out.seek(end)


def _euler(matrix):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return Rotation.from_matrix(matrix).as_euler('xyz',degrees=True)


def _arm_bind(names, parents, rest, basis, rest_pose):
    """Rotate each arm subtree while leaving parent-relative translations fixed."""
    if rest_pose not in ('a', 't'):
        raise ValueError('Unknown FBX rest pose.')
    target = np.radians(-FBX_A_POSE_DEGREES if rest_pose == 'a' else 0.)
    positions, axes = rest.copy(), basis.copy()
    defaults = {}
    indices = {name: index for index, name in enumerate(names)}
    for side in ('Left', 'Right'):
        arm, elbow = indices.get(side + 'Arm'), indices.get(side + 'ForeArm')
        if arm is None or elbow is None or parents[elbow] != arm:
            raise ValueError('FBX rest pose requires named upper arms and forearms.')
        direction = rest[elbow] - rest[arm]
        horizontal = np.hypot(direction[0], direction[2])
        if horizontal < 1e-10 and abs(direction[1]) < 1e-10:
            raise ValueError('FBX rest pose requires a nonzero upper-arm length.')
        # Tilt about a horizontal axis perpendicular to the arm's heading.
        # Use the anatomical outward direction when the arm is vertical.
        axis = (np.array((-direction[2], 0., direction[0])) / horizontal if horizontal >= 1e-10
                else np.array((0., 0., 1. if side == 'Left' else -1.)))
        rotation = Rotation.from_rotvec(axis * (target - np.arctan2(direction[1], horizontal))).as_matrix()
        subtree = np.zeros(len(parents), dtype=bool)
        subtree[arm] = True
        for joint in range(arm + 1, len(parents)):
            subtree[joint] = subtree[parents[joint]]
        positions[subtree] = (rest[subtree] - rest[arm]) @ rotation.T + rest[arm]
        axes[subtree] = rotation @ basis[subtree]
        defaults[arm] = basis[arm].T @ axes[arm]
    return positions, axes, defaults


def write(path, names, parents, rest, rest_frames, display, tip_local, frames, fps,
          transform=None, progress=lambda *args:None, rig_name='SourceAnimation', prepend_tpose=False,symmetric_bind=None,
          expected_bones=52, rest_pose=None, animated_joint_positions=False, compatible=False):
    """Write one committed mapped take; working rotation arrays are one bone wide.

    compatible=True writes the layout Maya 2020 imports directly (the same one
    the former Blender pass produced): complete Definitions, centimetre file
    unit with a x100 armature root, rest orientation baked into rotation keys
    instead of PreRotation, and translation/rotation/scaling curves per bone.
    """
    from .person_names import validate_name
    rig_name=validate_name(rig_name)
    n=len(frames);parents=np.asarray(parents);rest=np.asarray(rest,float)
    if n<1 or frames.shape!=(n,expected_bones,4,4) or not np.isfinite(fps) or fps<=0:
        raise ValueError('Invalid FBX frame dimensions/timing')
    if (len(names)!=expected_bones or len(set(names))!=expected_bones or parents.shape!=(expected_bones,)
            or parents[0]!=-1 or (not animated_joint_positions and names[0]!='Hips')):
        raise ValueError(f'Invalid {expected_bones}-bone FBX hierarchy')
    if any(not name.isascii() or any(c in name for c in ':\0\1') for name in names):
        raise ValueError('Invalid FBX bone name')
    if rest.shape!=(expected_bones,3) or np.shape(rest_frames)!=(expected_bones,3,3) or np.shape(display)!=(expected_bones,3,3) or np.shape(tip_local)!=(expected_bones,3):
        raise ValueError('Invalid FBX rest dimensions')
    first_parent=-1 if animated_joint_positions else 0
    if any(not first_parent<=parents[j]<j for j in range(1,expected_bones)):
        raise ValueError('Invalid FBX parents')
    for a in (rest,rest_frames,display,tip_local):
        if not np.isfinite(a).all():raise ValueError('Invalid FBX rest data')
    for a in (rest_frames,display):
        if np.max(abs(a.swapaxes(-1,-2)@a-np.eye(3)))>1e-5 or np.linalg.det(a).min()<.99999:
            raise ValueError('Invalid FBX rest rotation')
    source_display=display
    source_offsets=[rest[j] if p<0 else rest_frames[p].T@(rest[j]-rest[p]) for j,p in enumerate(parents)]
    if symmetric_bind is not None:
        from .export_options import symmetric_rest
        from .bone_overlay import reference_frame
        sole_offset = rest[[names.index('LeftToeBase'), names.index('RightToeBase')], 1].min()
        rest,ends=symmetric_rest(names,parents,symmetric_bind['rest'],symmetric_bind['ends'])
        rest[:, 1] += sole_offset
        display=[]
        for j in range(52):
            children=np.flatnonzero(parents==j)
            delta=rest[children].mean(0)-rest[j] if len(children) else ends[j]
            if np.linalg.norm(delta)<.001:delta=delta+[0.,.1,0.]
            display.append(reference_frame(delta))
        display=np.asarray(display);rest_frames=display
        tip_local=np.einsum('nji,nj->ni',display,ends)
    bind_positions, bind_axes, rest_defaults = rest, rest_frames, {}
    if rest_pose is not None:
        bind_positions, bind_axes, rest_defaults = _arm_bind(names, parents, rest, rest_frames, rest_pose)
    from .scene_camera import validate_transform
    transform=validate_transform(np.eye(4) if transform is None else transform)
    local_rest=[rest_frames[j] if p<0 else rest_frames[p].T@rest_frames[j] for j,p in enumerate(parents)]
    ids=np.arange(1000,1000+expected_bones);objects=[];connections=[]
    link=lambda a,b,p=None:connections.append(node('C','OO' if p is None else 'OP',int(a),int(b),*(() if p is None else (p,))))
    # Children every FBX SDK Model node carries after Properties70.
    _model_tail=(node('MultiLayer',0),node('MultiTake',0),node('Shading',True),node('Culling','CullingOff'))
    # Empty parent is an FBX armature container, not an extra animated bone.
    if compatible:
        objects.append(node('Model',900,rig_name+'\0\1Model','Null',children=[node('Version',232),properties(
            prop('Lcl Rotation','Lcl Rotation',0.,0.,0.,flags='A'),prop('Lcl Scaling','Lcl Scaling',100.,100.,100.,flags='A'),
            prop('DefaultAttributeIndex','int',0),prop('InheritType','enum',1)),*_model_tail]))
        objects.append(node('NodeAttribute',1999,rig_name+'\0\1NodeAttribute','Null',children=[node('TypeFlags','Null'),properties()]))
        link(1999,900)
    else:
        objects.append(node('Model',900,rig_name+'\0\1Model','Null',children=[node('Version',232),properties()]))
    link(900,0)
    for j,p in enumerate(parents):
        R=local_rest[j]
        t=rest[j] if p<0 else rest_frames[p].T@(rest[j]-rest[p])
        if compatible:
            # The node default is the rest orientation itself (no PreRotation).
            default=_euler(R@rest_defaults.get(j,np.eye(3)))
            children=[node('Version',232),properties(
                prop('Lcl Translation','Lcl Translation',*map(float,t),flags='A'),
                prop('Lcl Rotation','Lcl Rotation',*map(float,default),flags='A'),
                prop('Lcl Scaling','Lcl Scaling',1.,1.,1.,flags='A'),
                prop('DefaultAttributeIndex','int',0),prop('InheritType','enum',1)),*_model_tail]
        else:
            # The bind change lives in the static rotation. Keeping PreRotation and
            # the original Euler keys preserves the complete animated curve.
            default = _euler(rest_defaults[j]) if j in rest_defaults else (0., 0., 0.)
            children=[node('Version',232),properties(
                prop('Lcl Translation','Lcl Translation',*map(float,t),flags='A'),
                prop('Lcl Rotation','Lcl Rotation',*map(float,default),flags='A'),
                prop('Lcl Scaling','Lcl Scaling',1.,1.,1.,flags='A'),
                prop('PreRotation','Vector3D',*map(float,_euler(R))),
                prop('RotationActive','bool',True),prop('RotationOrder','enum',0),
                prop('InheritType','enum',1))]
        objects.append(node('Model',int(ids[j]),names[j]+'\0\1Model','LimbNode',children=children))
        objects.append(node('NodeAttribute',2000+j,names[j]+'\0\1NodeAttribute','LimbNode',children=[node('TypeFlags','Skeleton')]+([properties()] if compatible else [])))
        link(2000+j,ids[j]);link(ids[j],900 if p<0 else ids[p])
    markers=0
    for j in range(expected_bones):
        if animated_joint_positions or j in parents:continue
        marker=3000+j;markers+=1
        marker_props=[prop('Lcl Translation','Lcl Translation',*map(float,tip_local[j]),flags='A')]
        if compatible:
            marker_props+=[prop('Lcl Rotation','Lcl Rotation',0.,0.,0.,flags='A'),prop('Lcl Scaling','Lcl Scaling',1.,1.,1.,flags='A'),
                           prop('DefaultAttributeIndex','int',0),prop('InheritType','enum',1)]
        objects.append(node('Model',marker,names[j]+'_end\0\1Model','LimbNode',children=[node('Version',232),properties(*marker_props),*(_model_tail if compatible else [])]))
        objects.append(node('NodeAttribute',4000+j,names[j]+'_end\0\1NodeAttribute','LimbNode',children=[node('TypeFlags','Skeleton')]+([properties()] if compatible else [])))
        link(4000+j,marker);link(marker,ids[j])
    if not compatible:
        # Store an explicit bind-pose table in addition to the node defaults.
        pose_nodes=[node('PoseNode',children=[node('Node',900),node('Matrix',np.eye(4).T.reshape(-1))])]
        for j in range(expected_bones):
            M=np.eye(4);M[:3,:3]=bind_axes[j];M[:3,3]=bind_positions[j]
            pose_nodes.append(node('PoseNode',children=[node('Node',int(ids[j])),node('Matrix',M.T.reshape(-1))]))
        objects.append(node('Pose',5000,'BindPose\0\1Pose','BindPose',children=[node('Type','BindPose'),node('Version',100),node('NbPoseNodes',len(pose_nodes)),*pose_nodes]))
    # Zero-based file times import at frame 1 with Blender's default offset 1.
    key_count=n+int(bool(prepend_tpose))
    times=np.rint(np.arange(key_count)*TICKS/fps).astype(np.int64)
    stop=int(times[-1]);stack=6000;layer=6001
    objects.append(node('AnimationStack',stack,'Motion\0\1AnimStack','',children=[properties(
        prop('LocalStart','KTime',0),prop('LocalStop','KTime',stop),prop('ReferenceStart','KTime',0),prop('ReferenceStop','KTime',stop))]))
    objects.append(node('AnimationLayer',layer,'BaseLayer\0\1AnimLayer','',children=[properties()]))
    link(layer,stack)
    if compatible:
        # Centimetre file unit; the armature root's x100 scaling keeps values in metres.
        settings=properties(*(prop(k,'int',v) for k,v in [('UpAxis',1),('UpAxisSign',1),('FrontAxis',2),('FrontAxisSign',1),('CoordAxis',0),('CoordAxisSign',1)]),
            prop('UnitScaleFactor','double',1.),prop('OriginalUnitScaleFactor','double',1.),
            prop('TimeMode','enum',_FBX_TIME_MODES.get(float(fps),14)),prop('CustomFrameRate','double',float(fps)),
            prop('TimeSpanStart','KTime',0),prop('TimeSpanStop','KTime',stop))
    else:
        settings=properties(*(prop(k,'int',v) for k,v in [('UpAxis',1),('UpAxisSign',1),('FrontAxis',2),('FrontAxisSign',1),('CoordAxis',0),('CoordAxisSign',1)]),
            prop('UnitScaleFactor','double',100.),prop('OriginalUnitScaleFactor','double',100.),
            prop('TimeMode','enum',14),prop('CustomFrameRate','double',float(fps)),
            prop('TimeSpanStart','KTime',0),prop('TimeSpanStop','KTime',stop))

    def object_type(name,count,template=None):
        children=[node('Count',int(count))]
        if template:
            rows=tuple(tuple(np.int32(v) if isinstance(v,int) and not isinstance(v,bool) and row[1] not in ('KTime','ULongLong') else v for v in row) for row in _FBX_TEMPLATES[template])
            children.append(node('PropertyTemplate',template,children=[properties(*(node('P',*row) for row in rows))]))
        return node('ObjectType',name,children=children)

    if compatible:
        curve_nodes=3*expected_bones;curves_total=9*expected_bones
        definitions=[node('Version',100),node('Count',len(objects)+curve_nodes+curves_total),
            object_type('GlobalSettings',1),
            object_type('NodeAttribute',1+expected_bones+markers),
            object_type('Model',1+expected_bones+markers,'FbxNode'),
            object_type('AnimationStack',1,'FbxAnimStack'),
            object_type('AnimationLayer',1,'FbxAnimLayer'),
            object_type('AnimationCurveNode',curve_nodes,'FbxAnimCurveNode'),
            object_type('AnimationCurve',curves_total)]
    else:
        definitions=[node('Version',100),node('Count',len(objects))]

    # Stream nodes/curves individually so serialized animation never accumulates.
    with open(path,'xb') as out:
        out.write(b'Kaydara FBX Binary  \0\x1a\0'+struct.pack('<I',7400))
        _element(out,node('FBXHeaderExtension',children=[node('FBXHeaderVersion',1003),node('FBXVersion',7400),node('Creator','RGB MoCap')]))
        if compatible:
            # The FBX SDK verifies the binary footer against the file identity
            # written here (CreationTime and FileId); the footer below belongs
            # to these fixed values, the same ones Blender's exporter uses.
            _element(out,node('FileId',bytes.fromhex('28b32aebb624ccc2bfc8b02aa92bfcf1')))
            _element(out,node('CreationTime','1970-01-01 10:00:00:000'))
            _element(out,node('Creator','RGB MoCap'))
        _element(out,node('GlobalSettings',children=[node('Version',1000),settings]))
        if compatible:
            document_props=properties(node('P','SourceObject','object','',''),node('P','ActiveAnimStackName','KString','','',''))
        else:
            document_props=properties()
        _element(out,node('Documents',children=[node('Count',1),node('Document',800,'Scene','Scene',children=[document_props,node('RootNode',0)])]))
        _element(out,node('References'))
        _element(out,node('Definitions',children=definitions))
        start=out.tell();out.write(b'\0'*13+b'Objects')
        for item in objects:_element(out,item)
        nextid=10000
        def curves(j,kind,values):
            nonlocal nextid
            cid=nextid;nextid+=1
            _element(out,node('AnimationCurveNode',cid,('T' if kind.endswith('Translation') else 'R')+'\0\1AnimCurveNode','',children=[properties(*(prop('d|'+a,'Number',0.) for a in 'XYZ'))]))
            link(cid,layer);link(cid,ids[j],kind)
            for axis,a in enumerate('XYZ'):
                uid=nextid;nextid+=1
                _element(out,node('AnimationCurve',uid,'\0\1AnimCurve','',children=[node('Default',float(values[0,axis])),node('KeyVer',4008),
                    node('KeyTime',times),node('KeyValueFloat',values[:,axis].astype(np.float32)),
                    node('KeyAttrFlags',np.array([4],np.int32)),node('KeyAttrDataFloat',np.zeros(4,np.float32)),node('KeyAttrRefCount',np.array([key_count],np.int32))]))
                link(uid,cid,'d|'+a)
        def curve_node(j,kind,label,values):
            nonlocal nextid
            cid=nextid;nextid+=1
            _element(out,node('AnimationCurveNode',cid,label+'\0\1AnimCurveNode','',children=[properties(
                *(prop('d|'+a,'Number',float(values[0,axis]),flags='A') for axis,a in enumerate('XYZ')))]))
            link(cid,layer);link(cid,ids[j],kind)
            for axis,a in enumerate('XYZ'):
                uid=nextid;nextid+=1
                _element(out,node('AnimationCurve',uid,'\0\1AnimCurve','',children=[node('Default',float(values[0,axis])),node('KeyVer',np.int32(4008)),
                    node('KeyTime',times),node('KeyValueFloat',np.ascontiguousarray(values[:,axis],dtype=np.float32)),
                    node('KeyAttrFlags',np.array([4],np.int32)),node('KeyAttrDataFloat',np.zeros(4,np.float32)),node('KeyAttrRefCount',np.array([key_count],np.int32))]))
                link(uid,cid,'d|'+a)
        for j,p in enumerate(parents):
            world=np.asarray(frames[:,j,:3,:3],float)@display[j]
            if p<0:
                local=transform[:3,:3]@world
                positions=np.asarray(frames[:,j,:3,3],float)@transform[:3,:3].T+transform[:3,3]
                if not np.isfinite(positions).all():raise ValueError('Non-finite FBX root')
                if prepend_tpose:positions=np.concatenate((positions[:1],positions))
            else:
                parent=np.asarray(frames[:,p,:3,:3],float)@display[p]
                local=parent.swapaxes(-1,-2)@world
                source_parent=np.asarray(frames[:,p,:3,:3],float)@source_display[p]
                actual=np.einsum('tji,tj->ti',source_parent,np.asarray(frames[:,j,:3,3],float)-frames[:,p,:3,3])
                if not np.isfinite(actual).all():
                    raise ValueError('Non-finite FBX joint offset')
                if not animated_joint_positions and np.max(abs(actual-source_offsets[j]))>2e-5:
                    raise ValueError('Non-rigid bone offset in committed source animation')
                positions=actual
                if prepend_tpose:positions=np.concatenate((positions[:1],positions))
            if not np.isfinite(local).all():raise ValueError('Non-finite FBX animation')
            if compatible:
                if prepend_tpose:
                    if rest_pose is not None:
                        lead = transform[:3,:3]@bind_axes[j] if p<0 else local_rest[j]@rest_defaults.get(j,np.eye(3))
                    else:
                        lead = transform[:3,:3]@display[j] if p<0 else display[p].T@display[j]
                    seq=np.concatenate((lead[None],local))
                else:
                    seq=local
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore')
                    eul=np.radians(Rotation.from_matrix(seq).as_euler('xyz',degrees=True))
                angles=continuous_angles(eul)
                curve_node(j,'Lcl Translation','T',positions)
                curve_node(j,'Lcl Rotation','R',np.degrees(angles))
                curve_node(j,'Lcl Scaling','S',np.ones((key_count,3)))
                progress(j+1,expected_bones)
                continue
            if p<0:
                curves(j,'Lcl Translation',positions)
            elif animated_joint_positions:
                curves(j,'Lcl Translation',actual)
            if prepend_tpose and rest_pose is None:
                pose=transform[:3,:3]@display[j] if p<0 else display[p].T@display[j]
                local=np.concatenate((pose[None],local))
            pre = local_rest[j]
            angles = continuous_angles(np.radians(_euler(pre.T @ local)))
            if prepend_tpose and rest_pose is not None:
                leading = pre.T @ transform[:3,:3] @ bind_axes[j] if p < 0 else rest_defaults.get(j, np.eye(3))
                # Choose an equivalent leading key near the first motion key
                # without shifting or rewrapping any of the motion keys.
                pair = np.vstack((angles[0], np.radians(_euler(leading))))
                angles = np.vstack((continuous_angles(pair)[1], angles))
            curves(j,'Lcl Rotation',np.degrees(angles));progress(j+1,expected_bones)
        out.write(b'\0'*13);end=out.tell();out.seek(start);out.write(struct.pack('<IIIB',end,0,0,7));out.seek(end)
        _element(out,node('Connections',children=connections))
        if compatible:
            _element(out,node('Takes',children=[node('Current','Motion'),node('Take','Motion',children=[node('FileName','Motion.tak'),node('LocalTime',0,stop),node('ReferenceTime',0,stop)])]))
        else:
            _element(out,node('Takes',children=[node('Current','Motion')]))
        out.write(b'\0'*13)
        out.write(bytes.fromhex('fabcab09d0c8d466b176fb831cf7267e'))
        out.write(b'\0'*((-out.tell())%16));out.write(struct.pack('<I',7400));out.write(b'\0'*120)
        out.write(bytes.fromhex('f85a8c6adef5d97eece90ce3758f290b'))
