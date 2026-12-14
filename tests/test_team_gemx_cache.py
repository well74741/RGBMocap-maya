"""Windows tests of GEM-X local cache routing, without terms acceptance or downloads."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/team_gemx.ps1'
PRELUDE = r'''
$ErrorActionPreference = 'Stop'
$errors = @()
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:QA_GEMX_SCRIPT,[ref]$null,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$names = @('Get-PlainItem','Confirm-DirectoryPath','Copy-GemxRuntimeCacheFile','Install-GemxPythonHome',
           'Read-GemxInstallerLock','Assert-GemxDiskHeadroom','Get-GemxLongPathPolicy','Assert-GemxLongPaths',
           'Use-GemxRuntimeCache','Repair-GemxVenv','Write-TeamEvent','Confirm-GemxTerms',
           'Install-GemxNotices','Import-SharedGemxModel','Invoke-AppProcess','Invoke-AppBatch')
$defs = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $names },$false))
if ($defs.Count -ne $names.Count) { throw 'Cache helpers are missing' }
. ([scriptblock]::Create(($defs | ForEach-Object {$_.Extent.Text}) -join "`n"))
$app = $env:QA_GEMX_APP
$distribution = $env:QA_GEMX_SHARE
$tempDir = Join-Path (Split-Path -Parent $app) 'tmp'
$null = New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
'''


def pin(data, **extras):
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), **extras)


@unittest.skipUnless(os.name == 'nt' and shutil.which('powershell.exe'), 'Requires Windows PowerShell')
class GemxCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='gemx-cache-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root/'app'
        self.share = self.root/'共享试用'
        self.payload = self.share/'gemx-payload'

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def lock(self, name, data):
        self.put(self.app/'installer'/name, json.dumps(data).encode())

    def run_ps(self, code, **extra):
        env = {**os.environ, 'QA_GEMX_SCRIPT': str(SCRIPT), 'QA_GEMX_APP': str(self.app),
               'QA_GEMX_SHARE': str(self.share), **extra}
        result = subprocess.run(['powershell.exe','-NoProfile','-Command', PRELUDE+code+'\nexit 0\n'], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_routes_wheels_and_source_to_each_installer_cache(self):
        if shutil.disk_usage(self.root).free < 13*1024**3:
            self.skipTest('Production GEM-X setup keeps 12 GiB of disk headroom')
        original = b'pinned wheel bytes'
        source = b'official engine source asset'
        bad = b'wrong media'
        wheel = pin(original, filename='test_package-1.0-py3-none-any.whl', url='https://example.invalid/pkg')
        self.lock('runtime-lock.json', {'uv_version':'unrelated', 'groups':[{'packages':[wheel, wheel]}]})
        self.lock('git-support-lock.json', {'blender':pin(b'0'*len(bad)), 'ffmpeg':pin(b'missing')})
        commit = '1'*40
        self.lock('gemx-runtime-lock.json', {'packages':[wheel], 'source':pin(source, commit=commit)})
        cache = self.payload/'runtime-cache'
        relative = Path(wheel['sha256'])/wheel['filename']
        self.put(cache/'wheels'/relative, original)
        self.put(cache/'support/blender-4.5.0.zip', bad)
        self.put(cache/'source'/f'gem-x-{commit}.zip', source)
        self.put(cache/'wheels'/('2'*64)/'not_in_lock.whl', b'out of scope')
        run = lambda: self.run_ps("Use-GemxRuntimeCache 'base'\nUse-GemxRuntimeCache 'gemx'\n")
        run()
        self.assertEqual((self.app/'.setup/downloads'/relative).read_bytes(), original)
        self.assertEqual((self.app/'.setup/gemx-downloads'/wheel['filename']).read_bytes(), original)
        self.assertEqual((self.app/'.setup/gemx-downloads'/f'gem-x-{commit}.zip').read_bytes(), source)
        self.assertFalse((self.app/'.setup/bootstrap-git/support-downloads/blender-4.5.0.zip').exists())
        self.assertFalse(list(self.app.rglob('not_in_lock.whl')))
        self.assertFalse(list(self.app.rglob('.gemx-share-*')))
        self.put(self.app/'.setup/downloads'/relative, b'kept for the official installer to verify')
        run()
        self.assertEqual((self.app/'.setup/downloads'/relative).read_bytes(), b'kept for the official installer to verify')

    def test_gemx_stage_reports_whether_the_share_is_complete(self):
        if shutil.disk_usage(self.root).free < 13*1024**3:
            self.skipTest('Production GEM-X setup keeps 12 GiB of disk headroom')
        present = pin(b'w', filename='a-1.0-py3-none-any.whl', url='https://example.invalid/a')
        absent = pin(b'm', filename='b-1.0-py3-none-any.whl', url='https://example.invalid/b')
        source = b'official engine source asset'
        self.lock('gemx-runtime-lock.json', {'packages':[present, absent], 'source':pin(source, commit='3'*40)})
        cache = self.payload/'runtime-cache'
        self.put(cache/'wheels'/Path(present['sha256'])/present['filename'], b'w')
        self.put(cache/'source'/('gem-x-'+'3'*40+'.zip'), source)
        code = "$ok = Use-GemxRuntimeCache 'gemx'\nWrite-Host ('RESULT=' + $ok)\n"
        self.assertIn(b'RESULT=False', b' '.join(self.run_ps(code).split()))
        self.assertIn(b'fetches it: b-1.0-py3-none-any.whl', self.run_ps(code))  # names the file it cannot serve
        self.put(cache/'wheels'/Path(absent['sha256'])/absent['filename'], b'm')
        self.assertIn(b'RESULT=True', b' '.join(self.run_ps(code).split()))
        self.put(cache/'wheels'/Path(absent['sha256'])/absent['filename'], b'M')  # same size, other bytes
        self.assertIn(b'RESULT=True', b' '.join(self.run_ps(code).split()))  # the installer still verifies
        self.assertEqual((self.app/'.setup/gemx-downloads'/absent['filename']).read_bytes(), b'm')

    def test_private_python_archive_is_unpacked_and_version_checked(self):
        seed = Path('D:/RGBMoCap-Offline-Seed/.setup/python/cpython-3.10.22-windows-x86_64-none')
        if not (seed/'python.exe').is_file():
            self.skipTest('No local verified private Python build to package')
        name = 'cpython-3.10.22-windows-x86_64-none'
        archive = self.payload/'offline-seed/python'/(name+'.zip')
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for path in sorted(seed.rglob('*')):
                if path.is_file():
                    z.write(path, path.relative_to(seed))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        code = r'''
$wrong = Install-GemxPythonHome $env:QA_NAME '3.10.22' ('0'*64) $env:QA_BYTES
Write-Host ('WRONGDIGEST=' + $wrong)
$first = Install-GemxPythonHome $env:QA_NAME '3.10.22' $env:QA_SHA $env:QA_BYTES
Write-Host ('FIRST=' + $first)
$again = Install-GemxPythonHome $env:QA_NAME '3.10.22' $env:QA_SHA $env:QA_BYTES
Write-Host ('REUSED=' + $again)
'''
        env = dict(QA_NAME=name, QA_SHA=digest, QA_BYTES=str(archive.stat().st_size))
        out = b' '.join(self.run_ps(code, **env).split())
        self.assertIn(b'WRONGDIGEST=False', out)
        self.assertIn(b'FIRST=True', out)
        self.assertIn(b'REUSED=True', out)
        self.assertTrue((self.app/'.setup/python'/name/'python.exe').is_file())
        other = self.root/'other app'
        mismatch = "$mismatch = Install-GemxPythonHome $env:QA_NAME '3.9.1' $env:QA_SHA $env:QA_BYTES; Write-Host ('VERSION=' + $mismatch)"
        out = b' '.join(self.run_ps(mismatch, QA_GEMX_APP=str(other), **env).split())
        self.assertIn(b'VERSION=False', out)
        self.assertFalse((other/'.setup/python'/name).exists())
        if (other/'.setup/python').is_dir():
            self.assertFalse(list((other/'.setup/python').glob('*.gemx-python-*')))
            self.assertFalse(list((other/'.setup/python').glob('*.gemx-partial')))

    def test_prebuilt_engine_is_rebound_to_this_installation(self):
        base = self.app/'runtime_exmr/Lib/site-packages/torch/lib'
        base.mkdir(parents=True)
        dlls = {'cublas64_12.dll': b'cublas bytes', 'cudnn64_9.dll': b'cudnn bytes'}
        for name, data in dlls.items():
            (base/name).write_bytes(data)
        self.lock('gemx-runtime-lock.json', {'packages': [], 'shared_cuda_dlls': [
            dict(name=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            for name, data in dlls.items()]})
        engine = self.root/'unpacked'
        (engine/'Lib/site-packages/torch/lib').mkdir(parents=True)
        (engine/'Scripts').mkdir()
        (engine/'pyvenv.cfg').write_text(
            'home = D:\SomeoneElse\app\runtime_exmr\n'
            'include-system-site-packages = false\n'
            'version = 3.12.10\n'
            'executable = D:\SomeoneElse\app\runtime_exmr\python.exe\n', encoding='utf-8')
        code = r'''
$shared = Repair-GemxVenv $env:QA_ENGINE $app
Write-Host ('SHARED=' + $shared)
'''
        out = b' '.join(self.run_ps(code, QA_ENGINE=str(engine)).split())
        self.assertIn(b'SHARED=' + str(sum(len(v) for v in dlls.values())).encode(), out)
        cfg = (engine/'pyvenv.cfg').read_text(encoding='utf-8')
        expected = str(self.app/'runtime_exmr')
        self.assertIn('home = ' + expected, cfg)
        self.assertIn('executable = ' + expected + os.sep + 'python.exe', cfg)
        self.assertIn('include-system-site-packages = false', cfg)
        self.assertIn('version = 3.12.10', cfg)
        for name, data in dlls.items():
            self.assertEqual((engine/'Lib/site-packages/torch/lib'/name).read_bytes(), data)

    def test_model_share_needs_matching_notices_and_preserves_failed_local_import(self):
        data = b'not a real model'
        license_data = b'provider terms fixture'
        notice = b'provider attribution fixture'
        file = self.payload/'model-cache/body.ckpt'
        self.put(file, data)
        self.put(self.payload/'model-cache/detector.onnx', data)
        self.put(self.payload/'licenses/GEM-X-NVIDIA-Open-Model-License.txt', license_data)
        code = r'''
$models = @{gemx_pose='gemx/body.ckpt'; gemx_detector='gemx/detector.onnx'}
$approvedModelNotices = @{}
($env:QA_NOTICES | ConvertFrom-Json).PSObject.Properties | ForEach-Object {$approvedModelNotices[$_.Name]=$_.Value}
$pin = @{minimum_bytes=[long]$env:QA_MODEL_BYTES}
$target = Join-Path $app 'models/gemx/body.ckpt'
function Invoke-ModelCli([string]$ArgsText) {
    if ($ArgsText -notmatch '^import gemx_pose ".+\bbody\.ckpt"$') { throw 'Not the exact allowed model import' }
    $script:attempted = $true
    if ($env:QA_MODE -eq 'tainted') { [IO.File]::WriteAllText($target + '.receipt.json','local state'); throw 'fixture import failure' }
    return @{key='gemx_pose'}
}
$attempted = $false
if ($env:QA_MODE -eq 'tainted') {
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
    try { $null = Import-SharedGemxModel 'gemx_pose' $pin $target; throw 'Failed import was swallowed' }
    catch { if ($_.Exception.Message -notlike 'Import left local state*') { throw } }
} elseif ($env:QA_MODE -eq 'allowed') {
    if (!(Import-SharedGemxModel 'gemx_pose' $pin $target) -or !$attempted) { throw 'Expected validated model share import' }
    $attempted = $false
    if ((Import-SharedGemxModel 'gemx_detector' $pin $target) -or $attempted) { throw 'Weights without their own notices must stay upstream' }
} else {
    if ((Import-SharedGemxModel 'gemx_pose' $pin $target) -or $attempted) { throw 'Wrongly imported weights without notices' }
}
'''
        env = dict(QA_NOTICES=json.dumps({'GEM-X-NVIDIA-Open-Model-License.txt':pin(license_data),
                                          'Notice.txt':pin(notice)}), QA_MODEL_BYTES=str(len(data)))
        self.run_ps(code, QA_MODE='missing', **env)
        self.put(self.payload/'licenses/Notice.txt', notice)
        self.run_ps(code, QA_MODE='allowed', **env)
        self.assertEqual((self.app/'.setup/team-gemx-notices/Notice.txt').read_bytes(), notice)
        self.run_ps(code, QA_MODE='tainted', **env)
        self.assertTrue((self.app/'models/gemx/body.ckpt.receipt.json').is_file())


    def test_disk_headroom_is_checked_once_with_real_numbers(self):
        self.lock('runtime-lock.json', {'fresh_free_bytes_required': 10*1024**3, 'groups': []})
        code = r'''
try {
    Assert-GemxDiskHeadroom 'base' ([long]$env:QA_BYTES)
    Write-Host 'RESULT=allowed'
} catch { Write-Host ('RESULT=' + $_.Exception.Message) }
'''
        out = b' '.join(self.run_ps(code, QA_BYTES=str(1024*1024**3)).split())
        self.assertIn(b'RESULT=Not enough free space on', out)
        self.assertIn(b'1034 GiB needed', out)  # runtime estimate plus the share cache
        self.assertIn(b'10 GiB for the installed runtime', out)
        self.assertIn(b'1024 GiB copied from the share', out)
        self.assertIn(b'GiB free', out)
        self.assertIn(b'nothing was installed', out)
        self.assertIn(b'RESULT=allowed', b' '.join(self.run_ps(code, QA_BYTES='1').split()))

    def test_batch_output_is_captured_for_the_install_log(self):
        cmd = self.app/'install.cmd'
        cmd.parent.mkdir(parents=True, exist_ok=True)
        cmd.write_bytes(b'@echo off\r\necho out-marker\r\necho err-marker 1>&2\r\nexit /b 3\r\n')
        code = r'''
$run = Invoke-AppBatch 'install.cmd' '--offline' -Capture
Write-Host ('CODE=' + $run.Code)
Write-Host ('OUT=' + $run.Out.Trim())
Write-Host ('ERR=' + $run.Err.Trim())
$quiet = Invoke-AppBatch 'install.cmd' '--offline'
Write-Host ('QUIETCODE=' + $quiet.Code + ' QUIETOUT=' + [string]::IsNullOrEmpty($quiet.Out))
'''
        text = b' '.join(self.run_ps(code).split())
        self.assertIn(b'CODE=3', text)
        self.assertIn(b'OUT=out-marker', text)
        self.assertIn(b'ERR=err-marker', text)
        self.assertIn(b'QUIETCODE=3 QUIETOUT=True', text)

    def test_local_copy_failure_names_the_target_instead_of_the_share(self):
        data = b'share bytes'
        source = self.payload/'runtime-cache/support/blender-4.5.0.zip'
        self.put(source, data)
        blocker = self.app/'.setup/bootstrap-git/support-downloads'
        self.put(blocker, b'not a directory')
        code = r'''
try {
    $null = Copy-GemxRuntimeCacheFile $env:QA_SOURCE $env:QA_TARGET ([long]$env:QA_BYTES) $env:QA_SHA
    Write-Host 'RESULT=seeded'
} catch { Write-Host ('RESULT=' + $_.Exception.Message) }
'''
        env = dict(QA_SOURCE=str(source), QA_TARGET=str(blocker/'blender-4.5.0.zip'),
                   QA_BYTES=str(len(data)), QA_SHA=hashlib.sha256(data).hexdigest())
        out = b' '.join(self.run_ps(code, **env).split())
        self.assertIn(b'RESULT=Cannot copy the team runtime file blender-4.5.0.zip', out)


    def test_install_refuses_a_pc_without_long_path_support(self):
        code = r'''
try {
    Assert-GemxLongPaths
    Write-Host 'RESULT=allowed'
} catch { Write-Host ('RESULT=' + $_.Exception.Message) }
'''
        self.assertIn(b'RESULT=allowed', b' '.join(self.run_ps(code).split()))
        off = code + r'''
function Get-GemxLongPathPolicy { return 0 }
try {
    Assert-GemxLongPaths
    Write-Host 'RESULT2=allowed'
} catch { Write-Host ('RESULT2=' + $_.Exception.Message) }
'''
        text = b' '.join(self.run_ps(off).split())
        # Redirected input must never trigger the elevation prompt, only the instructions.
        self.assertIn(b'blocks file paths longer than 260 characters', text)
        self.assertNotIn(b'administrator approval [y/N]', text)
        self.assertIn(b'RESULT2=Long paths are still disabled', text)
        self.assertIn(b'LongPathsEnabled /t REG_DWORD /d 1', text)


    def test_progress_events_reach_only_the_launcher(self):
        events = self.root/'events.jsonl'
        code = r'''
$script:entryPath = ''
Write-TeamEvent 'cache' 'quiet.whl' 10 100
Write-Host ('QUIET=' + (Test-Path -LiteralPath $env:QA_EVENTS))
$EventLog = $env:QA_EVENTS
Write-TeamEvent 'cache' 'loud.whl' 20 100
Write-TeamEvent 'ready' 'ready' 1 1
Write-Host 'DONE'
'''
        out = self.run_ps(code, QA_EVENTS=str(events))
        self.assertIn(b'QUIET=False', out)
        rows = [json.loads(line) for line in events.read_text(encoding='utf-8').splitlines() if line.strip()]
        self.assertEqual([row['phase'] for row in rows], ['cache', 'ready'])
        self.assertEqual(rows[0]['message'], 'loud.whl')
        self.assertEqual((rows[0]['current'], rows[0]['total']), (20, 100))

    def test_launcher_consent_record_is_single_use_and_bounded(self):
        self.lock('runtime-lock.json', {'groups': []})
        now = datetime.datetime.utcnow().isoformat() + 'Z'
        good = {'schema': 1, 'kind': 'team-gemx-terms', 'accepted_at': now, 'entry_sha256': ''}
        code = r'''
$script:entryPath = ''
$ConsentRecord = $env:QA_RECORD
try { Confirm-GemxTerms; Write-Host 'RESULT=accepted' } catch { Write-Host ('RESULT=' + $_.Exception.Message) }
'''
        stale = self.root/'stale.json'
        stale.write_text(json.dumps(dict(good, accepted_at='2001-01-01T00:00:00Z')), encoding='utf-8')
        out = b' '.join(self.run_ps(code, QA_RECORD=str(stale)).split())
        self.assertIn(b'RESULT=The launcher consent record does not match this release or has expired', out)
        self.assertTrue(stale.is_file())
        other = self.root/'other.json'
        other.write_text(json.dumps(dict(good, kind='something-else')), encoding='utf-8')
        self.assertIn(b'does not match this release or has expired',
                      b' '.join(self.run_ps(code, QA_RECORD=str(other)).split()))
        live = self.root/'live.json'
        live.write_text(json.dumps(good), encoding='utf-8')
        self.assertIn(b'RESULT=accepted', b' '.join(self.run_ps(code, QA_RECORD=str(live)).split()))
        self.assertFalse(live.exists())  # consumed, so it cannot be replayed


if __name__ == '__main__':
    unittest.main()
