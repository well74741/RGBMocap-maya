"""Set first-launch GVHMR body choices after a fresh offline installation."""
import json
from pathlib import Path
import stat


def initialize(root):
    folder = Path(root) / 'config'
    folder.mkdir(exist_ok=True)
    info = folder.lstat()
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)):
        raise ValueError('Local config must not be a link or reparse point.')
    config = folder / 'local.json'
    profile = {'motion_model': 'gvhmr', 'default_settings': {'gvhmr_options': {
        'htd': False, 'footmr': False, 'handflow': False}}}
    try:
        with config.open('x', encoding='utf8') as stream:
            json.dump(profile, stream, indent=2)
            stream.write('\n')
    except FileExistsError:
        return False  # Never overwrite saved preferences on a retry.
    return True


if __name__ == '__main__':
    print('GVHMR body defaults saved.' if initialize(Path(__file__).resolve().parents[1])
          else 'Existing local settings kept.')
