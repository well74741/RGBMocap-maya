"""Verify that cleanup only touches our isolated test archives, never real user files."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/team_cleanup_downloads.ps1'
REVISION = 'b7ce9960f79711250547faba7b4c7c7a103dd0f2'
SOURCE = 'ffcb004214e487cb270886b089ec0f69e79e7496141875e5fce050594c6ae125'
GROUPS = ('shared','gui','flow','hand','htd','exmr')


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(os.name == 'nt' and shutil.which('powershell.exe'), 'Requires Windows PowerShell')
class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='rgbmocap-clean-qa-')
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.team = self.data / 'RGBMoCapTeamOnlineGVHMR'
        self.app = self.team / 'app'
        self.wheel = b'valid wheel placeholder'
        self.invalid_original = b'not actually same hash'
        self.media = b'valid media placeholder'
        self.good_rel = '.setup/downloads/'+sha(self.wheel)+'/valid.whl'
        self.wrong_rel = '.setup/downloads/'+sha(self.invalid_original)+'/wrong.whl'
        self.media_rel = '.setup/bootstrap-git/support-downloads/blender-4.5.0.zip'
        sid = subprocess.check_output(['powershell.exe', '-NoProfile', '-Command',
                                       '[Security.Principal.WindowsIdentity]::GetCurrent().User.Value'], timeout=30).decode().strip()
        marker = {'schema':1,'operator_sid':sid,'revision':REVISION,'source_sha256':SOURCE}
        self.write_json('.rgbmocap-team-gvhmr-online-owner.json', dict(marker,kind='owner'))
        self.write_json('.rgbmocap-team-gvhmr-online-ready.json', dict(marker,kind='ready'))
        self.write_json('SETUP_RECEIPT.json',{'schema':1,'runtimes':{g:{} for g in GROUPS}})
        def package(data, filename):
            return {'bytes':len(data),'sha256':sha(data),'filename':filename,'url':'https://example.invalid'}
        pins = {'groups':[{'key':'shared','packages':[package(self.wheel,'valid.whl'),
                                                    package(self.invalid_original,'wrong.whl')]}]}
        self.write_json('installer/runtime-lock.json',pins)
        self.write_json('installer/git-support-lock.json',{'blender':package(self.media,'b.zip'),
                                                          'ffmpeg':package(self.media,'f.zip')})
        self.write_json('.setup/git-runtime-state.json',{
            'lock_sha256':sha((self.app/'installer/runtime-lock.json').read_bytes()),
            'support_sha256':sha((self.app/'installer/git-support-lock.json').read_bytes())})
        for name in ('runtime/python.exe','runtime_exmr/python.exe','runtime_character/blender.exe','tools/bin/ffmpeg.exe'):
            self.write(name,b'not an executable, fixture only')
        for group in ('runtime_gui','runtime_flow','runtime_hand','runtime_htd'):
            (self.app/group).mkdir()
        for path, data in ((self.good_rel,self.wheel),(self.wrong_rel,b'x'*len(self.invalid_original)),
                           (self.media_rel,self.media)):
            self.write(path,data)
        self.untouched=['.setup/downloads/unfinished.partial', 'models/SMPLX_NEUTRAL.npz',
                        'projects/test/project.json', 'cache/track.bin', '.setup/bootstrap-git/uv.exe']
        for path in self.untouched:
            self.write(path,b'important fixture')

    def write(self, rel, data):
        path=self.app/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)

    def write_json(self, rel, data):
        self.write(rel,json.dumps(data).encode())

    def run_tool(self,*flags):
        return subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(SCRIPT),
                               '-LocalDataRoot',str(self.data),*flags],stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=50)

    def test_preview_leaves_all_files_untouched(self):
        r=self.run_tool('-ListFiles')
        self.assertEqual(r.returncode,0,r.stdout)
        self.assertIn(b'Preview: 3 installer archives',r.stdout)
        self.assertIn(b'Preview only. Nothing was deleted.',r.stdout)
        for name in [*self.untouched,self.good_rel,self.wrong_rel,self.media_rel]:
            self.assertTrue((self.app/name).is_file(),name)

    def test_pending_setup_is_never_cleaned(self):
        self.write('.setup/git-sync.pending',b'pending installation')
        r=self.run_tool('-ConfirmInConsole')
        self.assertEqual(r.returncode,1,r.stdout)
        self.assertIn(b'old install or repair is unfinished',r.stdout)
        self.assertTrue((self.app/self.good_rel).exists())

    def test_refuses_noninteractive_attempt(self):
        r=self.run_tool('-ConfirmInConsole')
        self.assertEqual(r.returncode,1,r.stdout)
        self.assertIn(b'Cleanup requires an interactive review',r.stdout)
        self.assertTrue((self.app/self.good_rel).exists())

    def test_remove_helper_only_deletes_verified_fixture_archives(self):
        # Load helper functions only. This tests deletion in our generated fixture;
        # it neither runs the real launcher nor fakes interactive approval.
        command=r'''
$ErrorActionPreference='Stop'
$ast=[System.Management.Automation.Language.Parser]::ParseFile($env:TEST_CLEANUP,[ref]$null,[ref]$null)
$defs=@($ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst]},$false))
. ([scriptblock]::Create(($defs|ForEach-Object {$_.Extent.Text}) -join "`n"))
$pin=@{runtime=(Load-Json (Join-Path $env:TEST_APP 'installer/runtime-lock.json'));
       support=(Load-Json (Join-Path $env:TEST_APP 'installer/git-support-lock.json'))}
$r=Remove-VerifiedDownloads @(Get-DownloadPlan $env:TEST_APP $pin)
if($r.Removed -ne 2 -or $r.Kept -ne 1){throw 'Unexpected protected fixture results.'}
'''
        r=subprocess.run(['powershell.exe','-NoProfile','-Command',command],
                         env={**os.environ,'TEST_CLEANUP':str(SCRIPT),'TEST_APP':str(self.app)},
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=50)
        self.assertEqual(r.returncode,0,r.stdout)
        self.assertFalse((self.app/self.good_rel).exists())
        self.assertFalse((self.app/self.media_rel).exists())
        for name in self.untouched+[self.wrong_rel]:
            self.assertTrue((self.app/name).is_file(),name)


if __name__=='__main__':
    unittest.main()
