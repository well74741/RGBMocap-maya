"""Windows tests of GEM-X local cache routing, without terms acceptance or downloads."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/team_gemx.ps1'
PRELUDE = r'''
$ErrorActionPreference = 'Stop'
$errors = @()
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:QA_GEMX_SCRIPT,[ref]$null,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$names = @('Get-PlainItem','Confirm-DirectoryPath','Copy-GemxRuntimeCacheFile','Read-GemxInstallerLock',
           'Use-GemxRuntimeCache','Install-GemxNotices','Import-SharedGemxModel')
$defs = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $names },$false))
if ($defs.Count -ne $names.Count) { throw 'Cache helpers are missing' }
. ([scriptblock]::Create(($defs | ForEach-Object {$_.Extent.Text}) -join "`n"))
$app = $env:QA_GEMX_APP
$distribution = $env:QA_GEMX_SHARE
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
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)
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

    def test_model_share_needs_matching_notices_and_preserves_failed_local_import(self):
        data = b'not a real model'
        license_data = b'provider terms fixture'
        notice = b'provider attribution fixture'
        file = self.payload/'model-cache/body.ckpt'
        self.put(file, data)
        self.put(self.payload/'model-cache/observations.pth', data)
        self.put(self.payload/'licenses/GEM-X-NVIDIA-Open-Model-License.txt', license_data)
        code = r'''
$models = @{gemx_pose='gemx/body.ckpt'; gemx_observations='gemx/observations.pth'}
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
    if ((Import-SharedGemxModel 'gemx_observations' $pin $target) -or $attempted) { throw 'Held-back weights must stay upstream' }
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


if __name__ == '__main__':
    unittest.main()
