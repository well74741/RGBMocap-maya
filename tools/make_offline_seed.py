"""Collect a private offline install seed from a known-good local Windows installation.

No downloads, project data, registered models, environment snapshots or credentials.
A seed is not a redistribution grant. Do not publish it without reviewing each artifact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
LOCK_FILES = ('installer/runtime-lock.json', 'installer/git-support-lock.json', 'installer/external-assets.json')


def sha(path):
    with path.open('rb') as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def plain(path, want_dir=False):
    info = path.lstat()
    reparse = getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
    if reparse or not (stat.S_ISDIR(info.st_mode) if want_dir else stat.S_ISREG(info.st_mode)):
        raise ValueError('Expected an ordinary file or directory: ' + str(path))
    return info


def safe_relative(value):
    path = PurePosixPath(value)
    if (path.is_absolute() or not path.parts or any(p in ('.', '..') for p in path.parts)
            or ':' in value or '\\' in value or value != path.as_posix()):
        raise ValueError('Unsafe locked input path: ' + value)
    return path


def from_root(root, name):
    parts = safe_relative(name).parts
    current = root
    for part in parts[:-1]:
        current /= part
        plain(current, want_dir=True)
    file = current / parts[-1]
    plain(file)
    return file


def python_files(root):
    plain(root, want_dir=True)
    for folder, directories, files in os.walk(root):
        current = Path(folder)
        directories[:] = sorted(d for d in directories if d != '__pycache__')
        for d in directories:
            plain(current / d, want_dir=True)
        for name in sorted(files):
            target = current / name
            if target.suffix.lower() not in ('.pyc', '.pyo'):
                plain(target)
                yield target.relative_to(root).as_posix()


def collect(installed, output, source=SOURCE):
    installed, output, source = (Path(os.path.abspath(p)) for p in (installed, output, source))
    plain(installed, want_dir=True)
    plain(output.parent, want_dir=True)
    real_installed, real_output = installed.resolve(), output.resolve()
    if real_output.is_relative_to(real_installed) or real_installed.is_relative_to(real_output):
        raise ValueError('Create the seed next to, not inside, the installed application.')
    if os.path.lexists(output):
        raise FileExistsError('Output already exists; nothing was overwritten: ' + str(output))
    contract = {name: sha(from_root(source, name)) for name in LOCK_FILES}
    if any(sha(from_root(installed, name)) != digest for name, digest in contract.items()):
        raise ValueError('The donor installation uses different runtime or auxiliary pins.')
    runtime, support, assets = [json.loads(from_root(source, name).read_text('utf-8')) for name in LOCK_FILES]
    inputs = {}

    def include(src, dest, pin=None):
        if dest in inputs:
            if inputs[dest] != (src, pin):
                raise ValueError('Conflicting locked asset: ' + dest)
        else:
            inputs[dest] = (src, pin)

    uv = '.setup/bootstrap-git/uv.exe'
    include(uv, uv, (None, runtime['uv_sha256']))
    for label in ('blender', 'ffmpeg'):
        spec = support[label]
        name = {'blender': 'blender-4.5.0.zip', 'ffmpeg': 'ffmpeg-7.1.1.zip'}[label]
        rel = '.setup/bootstrap-git/support-downloads/' + name
        include(rel, rel, (spec['bytes'], spec['sha256']))
    for group in runtime['groups']:
        for package in group['packages']:
            if package.get('url'):
                rel = '.setup/downloads/{sha256}/{filename}'.format(**package)
                include(rel, rel, (package['bytes'], package['sha256']))
    for version in sorted({group['python'] for group in runtime['groups']}):
        prefix = '.setup/python/cpython-' + version + '-windows-x86_64-none'
        from_root(installed, prefix + '/python.exe')  # Verify the managed root and base executable are present.
        for file in python_files(installed / prefix):
            rel = prefix + '/' + file
            include(rel, rel)
    for asset in assets['files']:
        rel = safe_relative(asset['path']).as_posix()
        include(rel, 'assets/' + rel, (asset['bytes'], asset['sha256']))

    seen = set()
    staged = Path(tempfile.mkdtemp(prefix='.rgbmocap-seed-', dir=output.parent))
    try:
        rows = []
        for name, (origin, pin) in sorted(inputs.items()):
            if name.lower() in seen:
                raise ValueError('Case-insensitive path collision: ' + name)
            seen.add(name.lower())
            donor = from_root(installed, origin)
            size, digest = donor.stat().st_size, sha(donor)
            if pin and ((pin[0] is not None and size != pin[0]) or digest != pin[1]):
                raise ValueError('Missing or damaged verified install input: ' + origin)
            dest = staged / safe_relative(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(donor, dest)
            if dest.stat().st_size != size or sha(dest) != digest:
                raise OSError('Seed copy did not verify: ' + name)
            rows.append(dict(path=name, size=size, sha256=digest))
        (staged / 'offline-seed.json').write_text(json.dumps(dict(schema=1, contract=contract, files=rows),
                                                              indent=2, ensure_ascii=True) + '\n', 'ascii')
        if os.path.lexists(output):
            raise FileExistsError('Output appeared during collection; no overwrite performed.')
        staged.rename(output)  # On Windows this refuses an existing destination.
    finally:
        if staged.exists():
            shutil.rmtree(staged)
    return len(rows), sum(item['size'] for item in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed-root', required=True, type=Path, help='Trustworthy, updater-verified local installation')
    parser.add_argument('--output', required=True, type=Path, help='New directory (no overwrite)')
    args = parser.parse_args()
    count, size = collect(args.installed_root, args.output)
    print(f'Private offline seed: {count} files, {size / 1024**3:.2f} GiB. No model weights copied.')


if __name__ == '__main__':
    main()
