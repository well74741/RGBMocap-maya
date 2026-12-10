"""Exercise managed setup with a tiny scratch checkout; never use the live cache."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'nt', 'Windows managed installer')
class GitManagedOfflineTests(unittest.TestCase):
    def setUp(self):
        from tools import git_managed_install, optional_support
        import runtime_support, stage_assets, support_components

        self.install = git_managed_install
        self.optional = optional_support
        source = self.install.ROOT
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'checkout'
        self.assets = self.root / '.setup/assets'
        self.resources = self.root / '.setup/bootstrap-git'
        for module in (self.install, runtime_support, stage_assets, support_components):
            self.start_patch(patch.object(module, 'ROOT', self.root))
        for name in ('installer/engine.py', 'installer/verify_runtime.py',
                     'mocap/runtime_registry.py', 'tools/runtime_support.py',
                     'tools/git_managed_install.py', 'tools/runtime_verification.py',
                     'tools/stage_assets.py', 'tools/support_components.py', 'tools/pinned_download.py'):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
        self.put(self.root / 'mocap/worker.py', b'')
        for name in ('requirements-windows.txt', 'requirements-flow-windows.txt', 'requirements-hand-windows.txt'):
            self.put(self.root / name, b'')

        self.uv = self.resources / 'uv.exe'
        self.put(self.uv, b'uv fixture')
        self.py310, self.py312 = (self.root / f'.setup/python/cpython-{v}-windows-x86_64-none/python.exe'
                                 for v in ('3.10.22', '3.12.10'))
        for path in (self.py310, self.py312):
            self.put(path, b'not a real interpreter')
        wheel_bytes = b'pinned wheel fixture'
        wheel = dict(name='fixture', filename='fixture-1.0-py3-none-any.whl',
                     url='https://files.pythonhosted.org/fixture.whl', **self.pin(wheel_bytes))
        self.wheel = self.root / '.setup/downloads' / wheel['sha256'] / wheel['filename']
        self.put(self.wheel, wheel_bytes)
        self.groups = dict(shared='runtime', gui='runtime_gui', flow='runtime_flow',
                           hand='runtime_hand', htd='runtime_htd', exmr='runtime_exmr')
        lock = dict(version='1', download_bytes=len(wheel_bytes), fresh_free_bytes_required=0,
                    uv_sha256=self.pin(self.uv.read_bytes())['sha256'],
                    registry_sha256=self.pin((self.root / 'mocap/runtime_registry.py').read_bytes())['sha256'],
                    groups=[dict(key=key, target=target,
                                 base=None if key in ('shared', 'exmr') else 'shared',
                                 python='3.12.10' if key == 'exmr' else '3.10.22', packages=[wheel])
                            for key, target in self.groups.items()])
        self.write_json('installer/runtime-lock.json', lock)

        native = 'prebuilt/_motion_correction.pyd'
        self.put(self.root / native, b'native fixture')
        self.blender = self.resources / 'support-downloads/blender-4.5.0.zip'
        self.ffmpeg = self.resources / 'support-downloads/ffmpeg-7.1.1.zip'
        support = dict(blender=self.archive(self.blender, 'blender', ('blender.exe',)),
                       ffmpeg=self.archive(self.ffmpeg, 'ffmpeg', ('ffmpeg.exe', 'ffprobe.exe')),
                       correction=dict(path=native, **self.pin(b'native fixture')))
        self.write_json('installer/git-support-lock.json', support)
        self.aux_name = 'third_party/GVHMR/auxiliary.pt'
        self.aux_bytes = b'pinned auxiliary fixture'
        self.put(self.assets / self.aux_name, self.aux_bytes)
        self.write_json('installer/external-assets.json', dict(files=[
            dict(path=self.aux_name, urls=['https://example.invalid/auxiliary.pt'], **self.pin(self.aux_bytes))]))
        self.http = self.start_patch(patch.object(urllib.request, 'urlopen', side_effect=AssertionError('network forbidden')))
        self.opener = self.start_patch(patch.object(urllib.request, 'build_opener', side_effect=AssertionError('network forbidden')))
        self.child = self.start_patch(patch.object(subprocess, 'Popen', side_effect=self.run_child))
        self.start_patch(patch.object(shutil, 'disk_usage', return_value=SimpleNamespace(free=40 * 1024**3)))
        self.prepare_optional = self.start_patch(patch.object(self.optional, 'prepare'))
        self.start_patch(patch('sys.stdout', new_callable=io.StringIO))

    def start_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    @staticmethod
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    @staticmethod
    def pin(data):
        return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

    def write_json(self, name, value):
        self.put(self.root / name, json.dumps(value).encode('utf8'))

    def archive(self, path, archive_root, members):
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, 'w') as archive:
            for name in members:
                archive.writestr(f'{archive_root}/{name}', b'archive fixture')
        return dict(url='https://example.invalid/' + path.name, archive_root=archive_root,
                    **self.pin(path.read_bytes()))

    def run_child(self, command, *, stdout, **kwargs):
        # Stub external programs, but use the real installer staging, cache checks and journal.
        if command[1:3] == ['pip', 'install']:
            self.assertIn('--offline', command)
            self.assertIn('--no-index', command)
            self.assertIn('--require-hashes', command)
            req = Path(command[command.index('-r') + 1]).read_text(encoding='utf8')
            self.assertEqual(req.strip(), self.wheel.as_uri() + ' --hash=sha256:' + self.wheel.parent.name)
            target = Path(command[command.index('--target') + 1])
            self.put(target / 'installed.txt', b'fixture')
        elif command[1:3] != ['python', 'install']:
            self.assertEqual(Path(command[4]).name, 'verify_runtime.py')
            stdout.write(json.dumps(dict(profile=json.loads(Path(command[6]).read_text(encoding='utf8'))['key'])))
        return SimpleNamespace(returncode=0, poll=lambda: 0)

    def run_setup(self, *args):
        with patch.object(sys, 'argv', ['git_managed_install.py', *args]):
            self.install.setup()

    def assert_no_network_or_optional(self):
        self.http.assert_not_called()
        self.opener.assert_not_called()
        self.prepare_optional.assert_not_called()

    def test_offline_promotes_all_groups_from_local_seed_then_reuses_verified_install(self):
        component_state = self.root / '.setup/git-components.json'
        self.put(component_state, b'existing optional component state')
        self.run_setup('--offline', '--assets-root', str(self.assets))
        self.assert_no_network_or_optional()
        receipt = json.loads((self.root / 'SETUP_RECEIPT.json').read_text(encoding='utf8'))
        self.assertEqual(set(receipt['group_ids']), set(self.groups))
        self.assertEqual(set(receipt['runtimes']), set(self.groups))
        self.assertFalse(receipt['models_included'])
        self.assertNotIn('profile', receipt)
        self.assertFalse((self.root / '.setup/git-sync.pending').exists())
        self.assertEqual((self.root / self.aux_name).read_bytes(), self.aux_bytes)
        self.assertTrue((self.root / 'runtime_character/blender.exe').is_file())
        self.assertTrue((self.root / 'tools/bin/ffmpeg.exe').is_file())
        self.assertEqual(component_state.read_bytes(), b'existing optional component state')
        commands = [call.args[0] for call in self.child.call_args_list]
        self.assertFalse(any(command[1:3] == ['python', 'install'] for command in commands))
        pip_calls = [command for command in commands if command[1:3] == ['pip', 'install']]
        self.assertEqual(len(pip_calls), len(self.groups))
        self.assertTrue(all('--no-python-downloads' in command for command in pip_calls))

        # Reuse verified live groups/support without requiring unused rebuild caches.
        for path in (self.wheel, self.ffmpeg, self.py312):
            path.unlink()
        self.child.reset_mock()
        self.run_setup('--offline')
        self.assert_no_network_or_optional()
        self.child.assert_not_called()

    def test_missing_and_corrupt_inputs_fail_closed_without_promoting(self):
        for path, damaged in (
            (self.wheel, None), (self.wheel, b'x' * self.wheel.stat().st_size),
            (self.ffmpeg, None), (self.blender, b'x' * self.blender.stat().st_size),
            (self.assets / self.aux_name, None), (self.assets / self.aux_name, b'x' * len(self.aux_bytes)),
            (self.py312, None), (self.uv, None), (self.uv, b'x' * self.uv.stat().st_size),
        ):
            with self.subTest(path=path, corrupt=damaged is not None):
                original = path.read_bytes()
                # A complete-looking .partial is not a final pinned cache file.
                partial = path.with_name(path.name + '.partial')
                partial.write_bytes(original)
                if damaged is None:
                    path.unlink()
                else:
                    path.write_bytes(damaged)
                try:
                    with self.assertRaises((RuntimeError, ValueError, FileNotFoundError)) as failure:
                        self.run_setup('--offline', '--assets-root', str(self.assets))
                    self.assertIn(str(path), str(failure.exception))
                    self.assert_no_network_or_optional()
                    self.child.assert_not_called()
                    self.assertFalse((self.root / 'SETUP_RECEIPT.json').exists())
                    self.assertFalse((self.root / self.aux_name).exists())
                    self.assertTrue((self.root / '.setup/git-sync.pending').is_file())
                    self.assertFalse(list((self.root / '.setup').glob('git-support-*')))
                    self.assertEqual(partial.read_bytes(), original)
                    if damaged is None:
                        self.assertFalse(path.exists())
                    else:
                        self.assertEqual(path.read_bytes(), damaged)
                finally:
                    path.write_bytes(original)
                    partial.unlink()

    def run_online_with_fake_downloads(self, *args):
        wheel_data, archive_data = self.wheel.read_bytes(), self.ffmpeg.read_bytes()
        self.wheel.unlink()
        self.ffmpeg.unlink()
        seen = []

        def open_response(request, *, timeout):
            url = request if isinstance(request, str) else request.full_url
            seen.append(url)
            data = {'https://example.invalid/auxiliary.pt': self.aux_bytes,
                    'https://files.pythonhosted.org/fixture.whl': wheel_data,
                    'https://example.invalid/ffmpeg-7.1.1.zip': archive_data}[url]
            stream = io.BytesIO(data)
            stream.status, stream.headers, stream.geturl = 200, {}, lambda: url
            return stream

        self.http.side_effect = open_response
        self.opener.side_effect = None
        self.opener.return_value = SimpleNamespace(open=open_response)
        self.run_setup(*args)
        self.assertCountEqual(seen, ['https://example.invalid/auxiliary.pt',
                                     'https://files.pythonhosted.org/fixture.whl',
                                     'https://example.invalid/ffmpeg-7.1.1.zip'])
        self.assertEqual(self.wheel.read_bytes(), wheel_data)
        self.assertEqual(self.ffmpeg.read_bytes(), archive_data)
        return [call.args[0][3] for call in self.child.call_args_list
                if call.args[0][1:3] == ['python', 'install']]

    def test_online_still_fetches_inputs_and_prepares_optional_support(self):
        self.assertEqual(self.run_online_with_fake_downloads(), ['3.10.22', '3.12.10'])
        self.prepare_optional.assert_called_once_with(self.root)

    def test_online_body_installs_only_shared_and_gui_and_skips_optional_support(self):
        self.py312.unlink()
        self.assertEqual(self.run_online_with_fake_downloads('--profile', 'gvhmr-body'), ['3.10.22'])
        self.prepare_optional.assert_not_called()
        self.assert_body_receipt()

    def assert_body_receipt(self):
        receipt = json.loads((self.root / 'SETUP_RECEIPT.json').read_text(encoding='utf8'))
        self.assertEqual(receipt['profile'], 'gvhmr-body')
        self.assertEqual(set(receipt['runtimes']), {'shared', 'gui'})
        self.assertEqual(set(receipt['group_ids']), {'shared', 'gui'})
        self.assertFalse(receipt['models_included'])
        self.assertFalse((self.root / '.setup/git-sync.pending').exists())
        self.assertEqual({p.name for p in self.root.glob('runtime*')}, {'runtime', 'runtime_gui', 'runtime_character'})
        self.assertTrue((self.root / 'runtime_character/blender.exe').is_file())
        self.assertTrue((self.root / 'tools/bin/ffmpeg.exe').is_file())
        self.assertTrue((self.root / 'tools/bin/ffprobe.exe').is_file())
        self.assertEqual((self.root / self.aux_name).read_bytes(), self.aux_bytes)

    def test_offline_body_cache_miss_retry_and_profile_protection(self):
        body = ('--offline', '--profile', 'gvhmr-body', '--assets-root', str(self.assets))
        self.py312.unlink()
        original = self.wheel.read_bytes()
        self.wheel.unlink()
        member = self.root / 'projects/keep/project.json'
        self.put(member, b'member data')
        with self.assertRaisesRegex(RuntimeError, 'missing or invalid pinned wheel'):
            self.run_setup(*body)
        pending = self.root / '.setup/git-sync.pending'
        body_marker = pending.read_bytes()
        self.assertIn(b'gvhmr-body', body_marker)
        with self.assertRaisesRegex(RuntimeError, 'Cannot switch installation profiles'):
            self.run_setup('--offline')
        self.assertEqual(pending.read_bytes(), body_marker)
        self.wheel.write_bytes(original)
        self.run_setup(*body)
        self.assert_body_receipt()
        receipt = self.root / 'SETUP_RECEIPT.json'
        before = receipt.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'Cannot switch installation profiles'):
            self.run_setup()
        self.assertEqual(receipt.read_bytes(), before)
        self.assertFalse(pending.exists())
        skipped = self.root / 'runtime_flow/user-data'
        self.put(skipped, b'other runtime')
        self.child.reset_mock()
        self.run_setup(*body, '--verify-all')
        commands = [call.args[0] for call in self.child.call_args_list]
        self.assertEqual([Path(c[6]).name for c in commands if Path(c[4]).name == 'verify_runtime.py'],
                         ['shared-verify-input.json', 'gui-verify-input.json'])
        self.assertFalse(any(c[1:3] in (['python', 'install'], ['pip', 'install']) for c in commands))
        self.assertEqual(member.read_bytes(), b'member data')
        self.assertEqual(skipped.read_bytes(), b'other runtime')
        self.assert_no_network_or_optional()

    def test_body_refuses_full_receipt_before_touching_pending(self):
        self.run_setup('--offline', '--assets-root', str(self.assets))
        receipt = self.root / 'SETUP_RECEIPT.json'
        before = receipt.read_bytes()
        pending = self.root / '.setup/git-sync.pending'
        marker = b'existing pending marker'
        self.put(pending, marker)
        with self.assertRaisesRegex(RuntimeError, 'Cannot switch installation profiles'):
            self.run_setup('--profile', 'gvhmr-body')
        self.assertEqual(receipt.read_bytes(), before)
        self.assertEqual(pending.read_bytes(), marker)

    def test_body_refuses_unmanaged_base_before_pending(self):
        runtime = self.root / 'runtime_exmr/user-data'
        self.put(runtime, b'other runtime')
        with self.assertRaisesRegex(RuntimeError, 'Existing unmanaged runtime files were preserved'):
            self.run_setup('--profile', 'gvhmr-body')
        self.assertFalse((self.root / '.setup/git-sync.pending').exists())
        self.assertEqual(runtime.read_bytes(), b'other runtime')

    def test_body_retry_recovers_its_journal(self):
        pending = self.root / '.setup/git-sync.pending'
        self.put(pending, self.install.BODY_PENDING.encode())
        incoming = self.root / '.setup/staging/interrupted/runtime'
        self.put(incoming / 'old-staged.py', b'interrupted')
        journal, transaction = self.install.begin(self.root)
        self.install.promote(self.root, journal, transaction, 'runtime', incoming)
        with self.assertRaisesRegex(RuntimeError, 'Cannot switch installation profiles'):
            self.run_setup()
        self.assertTrue(journal.is_file())
        self.assertTrue((self.root / 'runtime/old-staged.py').is_file())
        self.run_setup('--offline', '--profile', 'gvhmr-body', '--assets-root', str(self.assets))
        self.assert_body_receipt()
        self.assertFalse(journal.exists())
        self.assertFalse((self.root / 'runtime/old-staged.py').exists())
        self.assertTrue((incoming / 'old-staged.py').is_file())


@unittest.skipUnless(os.name == 'nt', 'Windows managed installer')
class BodyProfileContractTests(unittest.TestCase):
    def test_derived_lock_preserves_selected_rows_and_group_ids(self):
        from tools import git_managed_install  # Set up the installer helper import path.
        from installer import engine
        import runtime_support

        source = ROOT / 'installer/runtime-lock.json'
        registry = ROOT / 'mocap/runtime_registry.py'
        before = source.read_bytes(), registry.read_bytes()
        official = json.loads(before[0])
        with tempfile.TemporaryDirectory() as tmp:
            full = runtime_support.prepared_lock(Path(tmp) / 'full')
            body = runtime_support.prepared_lock(Path(tmp) / 'body', profile=git_managed_install.BODY_PROFILE)
            bundles = {p.name for p in (Path(tmp) / 'body/wheels').glob('*.whl')}
        self.assertEqual([g['key'] for g in body['groups']], ['shared', 'gui'])
        self.assertEqual(body['groups'], full['groups'][:2])
        for group, original in zip(body['groups'], official['groups']):
            expected = {**original, 'packages': [
                {**p, **({k: actual[k] for k in ('bytes', 'sha256')} if p.get('bundled') else {})}
                for p, actual in zip(original['packages'], group['packages'])
            ]}
            self.assertEqual(group, expected)
        self.assertEqual(bundles, {Path(p['bundled']).name for g in body['groups'] for p in g['packages'] if p.get('bundled')})
        ids = engine.group_ids(full)
        self.assertEqual(engine.group_ids(body), {k: ids[k] for k in ('shared', 'gui')})
        self.assertNotEqual(body['id'], full['id'])
        self.assertEqual(body['python_versions'], ['3.10.22'])
        self.assertEqual(body['fresh_free_bytes_required'], 24 * 1024**3)
        self.assertEqual(runtime_support.remote_wheel_bytes(full['groups']), 7501390969)
        self.assertEqual(runtime_support.remote_wheel_bytes(body['groups']), 3679524102)
        self.assertEqual((source.read_bytes(), registry.read_bytes()), before)

    def test_windows_cmd_offline_does_not_try_to_bootstrap_missing_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('install.cmd', 'tools/git_bootstrap.ps1'):
                GitManagedOfflineTests.put(root / name, (ROOT / name).read_bytes())
            # The pinned mock uv is deliberately not executable. The wrapper
            # must use the offline branch without invoking it or downloading.
            uv = b'uv fixture'
            GitManagedOfflineTests.put(root / '.setup/bootstrap-git/uv.exe', uv)
            GitManagedOfflineTests.put(root / 'installer/runtime-lock.json',
                                       json.dumps(dict(uv_sha256=hashlib.sha256(uv).hexdigest())).encode())
            result = subprocess.run([os.environ['COMSPEC'], '/d', '/c', r'.\install.cmd', '--offline', '--profile', 'gvhmr-body'],
                                    cwd=root, capture_output=True, text=True, errors='replace', timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Offline setup: missing private Python:', result.stderr)
