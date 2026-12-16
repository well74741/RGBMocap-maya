"""Install the pinned support components into an app that has its runtimes.

The prebuilt runtime package carries only the Python runtimes. Blender (used
for the Maya-compatible FBX), FFmpeg/ffprobe and the motion-correction module
are staged here with the official support_components.stage(), from the exact
pinned archives. Archives are taken from a local cache, then from a team share
cache, and downloaded only when neither has a valid copy.

Usage: python team_support.py <app root> [<share cache dir> ...]
"""
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from support_components import stage, valid  # noqa: E402

TARGETS = ('runtime_character', 'tools/bin', 'third_party/KimodoMotionCorrection/bin')


def emit(phase, message, current=0, total=0):
    print('@@TEAM@@' + json.dumps(dict(phase=phase, message=message, current=current, total=total),
                                  ensure_ascii=False), flush=True)


def present(app):
    return ((app / 'runtime_character/blender.exe').is_file() and
            (app / 'tools/bin/ffmpeg.exe').is_file() and (app / 'tools/bin/ffprobe.exe').is_file() and
            any((app / 'third_party/KimodoMotionCorrection/bin').glob('*.pyd')))


def seed_cache(cache, lock, sources):
    """Copy each pinned archive from the first source that has a valid copy."""
    cache.mkdir(parents=True, exist_ok=True)
    for key, name in (('blender', 'blender-4.5.0.zip'), ('ffmpeg', 'ffmpeg-7.1.1.zip')):
        spec = lock[key]
        target = cache / name
        if valid(target, spec):
            continue
        for folder in sources:
            candidate = Path(folder) / name
            if candidate.is_file() and candidate.stat().st_size == spec['bytes']:
                emit('support', '从共享盘复制 ' + name)
                temporary = target.with_name(target.name + '.' + uuid.uuid4().hex[:8] + '.tmp')
                shutil.copyfile(candidate, temporary)
                if valid(temporary, spec):
                    os.replace(temporary, target)
                    break
                temporary.unlink(missing_ok=True)


def main(argv):
    app = Path(argv[1]).resolve()
    sources = [Path(p) for p in argv[2:]]
    if present(app):
        print('Support components already present.')
        return 0
    lock = json.loads((app / 'installer/git-support-lock.json').read_text(encoding='utf-8'))
    cache = app / '.setup/bootstrap-git/support-downloads'
    seed_cache(cache, lock, sources)
    offline = all(valid(cache / n, lock[k]) for k, n in (('blender', 'blender-4.5.0.zip'), ('ffmpeg', 'ffmpeg-7.1.1.zip')))
    emit('support', '安装 Blender 与视频工具')
    work = app / '.setup' / ('support-' + uuid.uuid4().hex[:8])
    work.mkdir(parents=True)
    try:
        stage(work, cache, lock, offline=offline)
        for rel in TARGETS:
            source = work / rel
            target = app / rel
            if target.exists():
                continue          # never replace a component the member already has
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not present(app):
        raise SystemExit('Support components did not install completely.')
    emit('support', 'Blender 与视频工具已就位', 1, 1)
    print('Support components installed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
