#requires -Version 5.1
[CmdletBinding()]
param([string]$DistributionRoot, [string]$LocalRoot, [switch]$PrepareOnly,
      [string]$ConsentRecord, [string]$EventLog, [switch]$RefreshSource)

# Set only in the team publisher's verified release copy. The Git template is
# intentionally unconfigured; do not select trust metadata from the payload.
$bodyRevision = ''
$bodySha256 = ''
$ErrorActionPreference = 'Stop'
try {
    if ($bodyRevision -cnotmatch '\A[0-9a-f]{40}\z' -or $bodySha256 -cnotmatch '\A[0-9a-f]{64}\z') {
        throw 'The maintainer has not published a verified GVHMR body edition.'
    }
    & (Join-Path $PSScriptRoot 'team_gvhmr_online.ps1') -DistributionRoot $DistributionRoot `
        -LocalRoot $LocalRoot -PrepareOnly:$PrepareOnly -BodyEdition `
        -ReleaseRevision $bodyRevision -ReleaseSha256 $bodySha256 `
        -ConsentRecord $ConsentRecord -EventLog $EventLog -RefreshSource:$RefreshSource
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine('Team GVHMR Body: ' + $_.Exception.Message)
    exit 1
}
