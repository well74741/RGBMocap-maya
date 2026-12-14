"""Create a synthetic deformation-free clip with the real RGBMoCap FBX writer."""
from pathlib import Path
import sys


def main(root, output):
    sys.path.insert(0, root)
    import numpy as np
    from scipy.spatial.transform import Rotation
    from mocap.fbx_writer import write
    from mocap.mixamo_rig import skeleton

    body = np.array([
        [0, .93, 0], [.1, .92, 0], [-.1, .92, 0], [0, 1.04, 0],
        [.1, .50, .025], [-.1, .50, .025], [0, 1.17, 0], [.1, .084, 0], [-.1, .084, 0],
        [0, 1.30, 0], [.1, .020, .15], [-.1, .020, .15], [0, 1.47, 0], [.06, 1.43, 0],
        [-.06, 1.43, 0], [0, 1.61, 0], [.19, 1.43, 0], [-.19, 1.43, 0],
        [.47, 1.43, 0], [-.47, 1.43, 0], [.72, 1.43, 0], [-.72, 1.43, 0],
    ])
    spec = skeleton(body)
    rest, parents, names = spec['rest'].astype(float), spec['parents'], spec['names']
    basis = np.tile(np.eye(3), (len(rest), 1, 1))
    frames = np.tile(np.eye(4), (11, len(rest), 1, 1))
    for i in range(len(frames)):
        turns = {'LeftArm': ('z', -24 + 2*i), 'LeftForeArm': ('y', -5 - 3*i),
                 'RightArm': ('z', 16 - i), 'LeftUpLeg': ('x', 8 + i), 'RightLeg': ('x', 4*i)}
        for j, name in enumerate(names):
            local = np.eye(4)
            p = parents[j]
            local[:3, 3] = rest[j] + [0., 0., .034*i] if p < 0 else rest[j] - rest[p]
            if name in turns:
                axis, angle = turns[name]
                local[:3, :3] = Rotation.from_euler(axis, angle, degrees=True).as_matrix()
            frames[i, j] = local if p < 0 else frames[i, p] @ local
    write(Path(output), names, parents, rest, basis, basis, spec['ends'], frames, 30.,
          rest_pose='t', prepend_tpose=True, rig_name='RGBMoCapTest')


if __name__ == '__main__':
    main(*sys.argv[1:3])
