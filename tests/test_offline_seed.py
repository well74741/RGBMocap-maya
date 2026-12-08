import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.make_offline_seed import collect, safe_relative
from tools.prime_offline_body import initialize


def digest(value):
    return hashlib.sha256(value).hexdigest()


class OfflineSeedTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'source'
        self.donor = self.root / 'donor'
        self.output = self.root / 'kit'
        wheel_data = b'synthetic wheel'
        self.wheel = '.setup/downloads/' + digest(wheel_data) + '/synthetic.whl'
        self.files = {'.setup/bootstrap-git/uv.exe': b'uv',
                      '.setup/bootstrap-git/support-downloads/blender-4.5.0.zip': b'blender',
                      '.setup/bootstrap-git/support-downloads/ffmpeg-7.1.1.zip': b'ffmpeg',
                      '.setup/python/cpython-3.10.22-windows-x86_64-none/python.exe': b'python',
                      self.wheel: wheel_data,
                      'third_party/verified/data.bin': b'asset'}
        for path, data in self.files.items():
            self.write(self.donor / path, data)
        self.write(self.donor / 'models/private.npz', b'never copy')
        self.write(self.donor / '.setup/app.lock', b'never copy')
        spec = lambda data: dict(bytes=len(data), sha256=digest(data))
        locks = {
            'runtime-lock.json': dict(uv_sha256=digest(b'uv'), groups=[dict(python='3.10.22', packages=[
                dict(filename='synthetic.whl', url='https://example.invalid', **spec(wheel_data))])]),
            'git-support-lock.json': dict(blender=spec(b'blender'), ffmpeg=spec(b'ffmpeg')),
            'external-assets.json': dict(files=[dict(path='third_party/verified/data.bin', **spec(b'asset'))]),
        }
        for name, data in locks.items():
            for root in self.source, self.donor:
                self.write(root / 'installer' / name, json.dumps(data).encode())

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_exact_files_and_no_overwrite(self):
        count, _ = collect(self.donor, self.output, self.source)
        self.assertEqual(count, len(self.files))
        manifest = json.loads((self.output / 'offline-seed.json').read_text())
        self.assertEqual({row['path'] for row in manifest['files']},
                         {n if n.startswith('.setup/') else 'assets/' + n for n in self.files})
        self.assertFalse((self.output / 'models').exists())
        self.assertFalse((self.output / '.setup/app.lock').exists())
        with self.assertRaises(FileExistsError):
            collect(self.donor, self.output, self.source)

    def test_bad_digest_stops_without_publishing(self):
        (self.donor / self.wheel).write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'verified install input'):
            collect(self.donor, self.output, self.source)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.rgbmocap-seed-*')))

    def test_source_contract_and_path_limits(self):
        (self.source / 'installer/runtime-lock.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'different runtime'):
            collect(self.donor, self.output, self.source)
        for bad in ('a/../b', '/one', 'C:/one', 'x\\y', 'a//b'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                safe_relative(bad)

    def test_body_defaults_are_new_install_only(self):
        self.assertTrue(initialize(self.donor))
        config = self.donor / 'config/local.json'
        actual = json.loads(config.read_text())
        self.assertEqual(actual['motion_model'], 'gvhmr')
        self.assertFalse(any(actual['default_settings']['gvhmr_options'].values()))
        config.write_text('{"keep":true}')
        self.assertFalse(initialize(self.donor))
        self.assertEqual(json.loads(config.read_text()), {'keep': True})


if __name__ == '__main__':
    unittest.main()
