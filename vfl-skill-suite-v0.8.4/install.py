"""Install the five native VFL skills into an explicit host skill directory. No CLI detection."""
import argparse
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parent
if not (ROOT/'vfl-workflow').exists() and (ROOT/'skills').is_dir():
    ROOT=ROOT/'skills'
SKILLS=('vfl-workflow','vfl-reviewer','vfl-generator','vfl-reviser','vfl-structure-parser')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skills-dir',type=Path,required=True,help='existing or new parent directory for the five skills')
    parser.add_argument('--check',action='store_true',help='verify source and destination without writing')
    args=parser.parse_args()
    dest=args.skills_dir.expanduser().resolve()
    if dest.exists() and not dest.is_dir():
        raise ValueError('Expected a directory')
    for name in SKILLS:
        src=ROOT/name
        if src.is_symlink() or not (src/'SKILL.md').is_file():
            raise ValueError('Missing skill or linked source: '+name)
        if dest==src or src in dest.parents:
            raise ValueError('Choose a destination outside the source skills')
        if (dest/name).is_symlink() or (dest/name).exists():
            raise ValueError('Existing skill, back up outside skill search paths first: '+str(dest/name))
        if any(p.is_symlink() for p in src.rglob('*')):
            raise ValueError('Unexpected link in source: '+name)
    print('Native subagent skills:',dest)
    if not args.check:
        dest.mkdir(parents=True,exist_ok=True)
        for name in SKILLS:
            shutil.copytree(ROOT/name,dest/name,ignore=shutil.ignore_patterns('tests','__pycache__','*.pyc','.DS_Store'))
        print('Installed 5 skills. Reload skills in your current host.')


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError) as exc:
        sys.exit(str(exc))
