"""Windows smoke tests for the combined launcher route (no installs/downloads)."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/team_start.ps1'


@unittest.skipUnless(os.name == 'nt' and shutil.which('powershell.exe'), 'Requires Windows PowerShell')
class TeamStartTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='rgbmocap-route-')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.share = self.root / '共享 模拟'
        self.data = self.root / 'local seat'
        self.share.mkdir()

    def file(self, name, text='fixture'):
        path = self.share / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='ascii')
        return path

    def run_script(self, script=SCRIPT, *params):
        env = {**os.environ, 'HTTP_PROXY': 'http://127.0.0.1:1', 'HTTPS_PROXY': 'http://127.0.0.1:1'}
        return subprocess.run(['powershell.exe', '-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                               '-File', str(script), '-DistributionRoot', str(self.share),
                               '-LocalDataRoot', str(self.data), *params], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, timeout=30)

    def plan(self, route):
        run = self.run_script(SCRIPT, '-PlanOnly')
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn(f'Team RGB MoCap route: {route}'.encode(), run.stdout)

    def test_program_only_goes_to_explicit_online_entry(self):
        self.file('payload/source.zip')
        self.file('payload/support-cache/blender-4.5.0.zip')
        self.plan('online')
        self.assertFalse(self.data.exists())  # planning has no local side effects

    def test_complete_offline_layout_is_preferred_on_clean_pc(self):
        for f in ('release.json', 'source.zip', 'seed/offline-seed.json'):
            self.file('payload/' + f)
        self.plan('offline')
        self.assertFalse(self.data.exists())

    def test_remembers_existing_online_install_when_offline_kit_arrives(self):
        for name in ('release.json', 'source.zip', 'seed/offline-seed.json'):
            self.file('payload/' + name)
        (self.data/'RGBMoCapTeamOnlineGVHMR/app').mkdir(parents=True)
        self.plan('online')

    def test_body_release_used_on_clean_pc_without_offline_payload(self):
        self.file('payload/body-source.zip')
        self.plan('body')
        self.assertFalse(self.data.exists())

    def test_existing_full_online_install_is_not_replaced_by_body(self):
        self.file('payload/body-source.zip')
        (self.data/'RGBMoCapTeamOnlineGVHMR/app').mkdir(parents=True)
        self.plan('online')

    def test_installed_body_keeps_its_route_without_payload(self):
        (self.data/'RGBMoCapTeamGVHMRBody/app').mkdir(parents=True)
        self.plan('body')

    def test_complete_offline_package_still_wins_over_body_for_new_seats(self):
        for f in ('release.json', 'source.zip', 'seed/offline-seed.json', 'body-source.zip'):
            self.file('payload/' + f)
        self.plan('offline')

    def test_existing_offline_app_path_even_if_unmanaged_does_not_fall_back(self):
        root = self.data/'RGBMoCapTeam'
        root.mkdir(parents=True)
        (root/'app').write_text('unmanaged', encoding='ascii')
        (self.data/'RGBMoCapTeamOnlineGVHMR/app').mkdir(parents=True)
        self.plan('offline')

    def test_offline_child_failure_does_not_call_online_child(self):
        for f in ('release.json', 'source.zip', 'seed/offline-seed.json'):
            self.file('payload/' + f)
        source = self.file('tools/team_start.ps1', SCRIPT.read_text('ascii'))
        self.file('tools/team_desktop.ps1',
                  'param($DistributionRoot,$LocalRoot,[switch]$PrepareOnly)\n'
                  'Write-Host "offline stub called $PrepareOnly"\nexit 7\n')
        self.file('tools/team_gvhmr_online.ps1', 'Write-Host "online stub called"\nexit 0\n')
        result = self.run_script(source, '-PrepareOnly')
        self.assertEqual(result.returncode, 7, result.stdout)
        self.assertIn(b'offline stub called True', result.stdout)
        self.assertNotIn(b'online stub called', result.stdout)

    def test_dispatches_explicit_online_child_when_no_offline_payload(self):
        source = self.file('tools/team_start.ps1', SCRIPT.read_text('ascii'))
        self.file('tools/team_desktop.ps1', 'Write-Host "offline stub called"\nexit 8\n')
        self.file('tools/team_gvhmr_online.ps1',
                  'param($DistributionRoot,$LocalRoot,[switch]$PrepareOnly)\n'
                  'Write-Host "online stub called $LocalRoot"\nexit 0\n')
        result = self.run_script(source, '-PrepareOnly')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(b'online stub called', result.stdout)
        self.assertIn(b'RGBMoCapTeamOnlineGVHMR', result.stdout)
        self.assertNotIn(b'offline stub called', result.stdout)

    def test_media_cache_copies_exact_bytes_and_preserves_existing_files(self):
        expected = b'valid-archive-placeholder'
        wrong = b'x' * len(expected)
        pin = {'bytes': len(expected), 'sha256': hashlib.sha256(expected).hexdigest()}
        app = self.root / 'sample-app'
        lock = app / 'installer/git-support-lock.json'
        lock.parent.mkdir(parents=True)
        lock.write_text(json.dumps({'blender': pin, 'ffmpeg': pin}), encoding='utf-8')
        self.file('payload/support-cache/blender-4.5.0.zip').write_bytes(expected)
        self.file('payload/support-cache/ffmpeg-7.1.1.zip').write_bytes(wrong)
        cache = app / '.setup/bootstrap-git/support-downloads'
        env = {**os.environ, 'RGB_TEST_ONLINE_SCRIPT': str(SCRIPT.with_name('team_gvhmr_online.ps1')),
               'RGB_TEST_SHARE': str(self.share), 'RGB_TEST_APP': str(app)}
        command = r'''
$ErrorActionPreference = 'Stop'
$tree = [System.Management.Automation.Language.Parser]::ParseFile($env:RGB_TEST_ONLINE_SCRIPT, [ref]$null, [ref]$null)
$names = @('Get-PlainItem', 'Confirm-DirectoryPath', 'Use-SharedSupportCache')
$functions = @($tree.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -in $names
}, $false))
if ($functions.Count -ne $names.Count) { throw 'Expected the three local media cache helpers.' }
. ([scriptblock]::Create(($functions | ForEach-Object {$_.Extent.Text}) -join "`n"))
Use-SharedSupportCache $env:RGB_TEST_SHARE $env:RGB_TEST_APP
'''

        def install_cache():
            run = subprocess.run(['powershell.exe', '-NoProfile', '-Command', command], env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
            self.assertEqual(run.returncode, 0, run.stdout)
            return run.stdout

        self.assertIn(b'Using verified team support file: blender-4.5.0.zip', install_cache())
        self.assertEqual((cache/'blender-4.5.0.zip').read_bytes(), expected)
        self.assertFalse((cache/'ffmpeg-7.1.1.zip').exists())
        self.assertFalse(list(cache.glob('.shared-support-*')))
        (cache/'blender-4.5.0.zip').write_bytes(b'an earlier cache file')
        install_cache()
        self.assertEqual((cache/'blender-4.5.0.zip').read_bytes(), b'an earlier cache file')

    def test_online_approval_accepts_case_and_spacing_but_not_other_answers(self):
        env = {**os.environ, 'RGB_TEST_ONLINE_SCRIPT': str(SCRIPT.with_name('team_gvhmr_online.ps1'))}
        command = r'''
$ErrorActionPreference = 'Stop'
$tree = [System.Management.Automation.Language.Parser]::ParseFile($env:RGB_TEST_ONLINE_SCRIPT, [ref]$null, [ref]$null)
$functions = @($tree.FindAll({ param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Test-OnlineApproval'
}, $false))
if ($functions.Count -ne 1) { throw 'Expected exactly one approval decision helper.' }
# Load just the pure predicate. Do not run the launcher or fake operator consent.
. ([scriptblock]::Create($functions[0].Extent.Text))
foreach ($word in @('YES','yes','Yes','  YeS  ')) {
    if (!(Test-OnlineApproval $word)) { throw "Affirmative input rejected: $word" }
}
foreach ($word in @('', 'no', 'Y', 'yes please', 'YES NO', $null)) {
    if (Test-OnlineApproval $word) { throw "Unrecognized input accepted: $word" }
}
'''
        run = subprocess.run(['powershell.exe', '-NoProfile', '-Command', command], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout)


if __name__ == '__main__':
    unittest.main()
