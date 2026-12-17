"""Read the installation edition without loading Qt, workers or the runtime registry."""
import json
from pathlib import Path

GVHMR_BODY = 'gvhmr-body'
GEMX_BODY = 'gemx-body'
GEMX_OWNER = '.rgbmocap-team-gemx-owner.json'


def installed_profile(root=None):
    """Only an explicit root receipt opts in; everything else remains full.

    A Team GEM-X install is written by team_gemx.ps1, which stamps the owner
    record into the app root. Older releases unpacked the GVHMR body receipt
    into it, so the owner record wins over that stale receipt value.
    """
    if root is None:
        from .paths import ROOT
        root = ROOT
    root = Path(root)
    if (root / GEMX_OWNER).is_file():
        return GEMX_BODY
    try:
        receipt = json.loads((root / 'SETUP_RECEIPT.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return 'full'
    if isinstance(receipt, dict) and receipt.get('profile') == GEMX_BODY:
        return GEMX_BODY
    return GVHMR_BODY if isinstance(receipt, dict) and receipt.get('profile') == GVHMR_BODY else 'full'
