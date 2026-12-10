"""Read the installation edition without loading Qt, workers or the runtime registry."""
import json
from pathlib import Path

GVHMR_BODY = 'gvhmr-body'


def installed_profile(root=None):
    """Only an explicit root receipt opts in; everything else remains full."""
    if root is None:
        from .paths import ROOT
        root = ROOT
    try:
        receipt = json.loads((Path(root) / 'SETUP_RECEIPT.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return 'full'
    return GVHMR_BODY if isinstance(receipt, dict) and receipt.get('profile') == GVHMR_BODY else 'full'
