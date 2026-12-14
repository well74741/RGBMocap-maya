"""Set first-launch GVHMR body choices for the team install.

The HTD, FootMR and HandFlow weights are separate downloads. Until they are
provisioned, a body reconstruction only runs with all three off, so this is the
team baseline. A config that already carries a member's own gvhmr_options is
left exactly as it is.
"""
import json
from pathlib import Path
import stat


def _is_link(info):
    return getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


def initialize(root):
    folder = Path(root) / 'config'
    folder.mkdir(exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or _is_link(info):
        raise ValueError('Local config must not be a link or reparse point.')

    config = folder / 'local.json'
    existing = {}
    if config.exists():
        # A config can exist before the team launcher runs, for example when the
        # app was opened once during an interrupted install.
        try:
            existing = json.loads(config.read_text(encoding='utf8'))
        except ValueError:
            return False  # Unreadable settings are kept, never replaced.
        if not isinstance(existing, dict):
            return False
        settings = existing.get('default_settings')
        saved_options = settings.get('gvhmr_options') if isinstance(settings, dict) else None
        if isinstance(saved_options, dict) and any(key in saved_options for key in ('htd', 'footmr', 'handflow')):
            return False  # The member already saved their own choice.

    settings = dict(existing.get('default_settings') or {})
    options = dict(settings.get('gvhmr_options') or {})
    options.update(htd=False, footmr=False, handflow=False)
    settings['gvhmr_options'] = options
    profile = dict(existing)
    profile['motion_model'] = profile.get('motion_model', 'gvhmr')
    profile['default_settings'] = settings

    temporary = config.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(profile, indent=2) + '\n', encoding='utf8')
    temporary.replace(config)
    return True


if __name__ == '__main__':
    print('GVHMR body defaults saved.' if initialize(Path(__file__).resolve().parents[1])
          else 'Existing local settings kept.')
