"""Install five local Skills and a restricted worker. Never edit OpenCode settings or existing files."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
if not (ROOT/'vfl-workflow').exists() and (ROOT/'skills').is_dir():
    ROOT=ROOT/'skills'
NAMES=['vfl-workflow','vfl-reviewer','vfl-reviser','vfl-generator','vfl-structure-parser']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project',type=Path,required=True)
    p.add_argument('--major',choices=('1','2'))
    p.add_argument('--exe',default='opencode')
    p.add_argument('--check',action='store_true',help='print planned changes only')
    args=p.parse_args()
    project=args.project.resolve()
    if not project.is_dir():
        raise ValueError('Project directory not found')
    major=args.major
    if not major:
        exe=shutil.which(args.exe)
        if not exe:
            raise ValueError('OpenCode unavailable. Use --major 1 or 2 if version is known.')
        proc=subprocess.run([exe,'--version'],capture_output=True,timeout=15)
        match=re.search(rb'\bv?([12])\.\d+\.\d+\b',proc.stdout)
        if proc.returncode or not match:
            raise ValueError('Unknown OpenCode version. Verify the major version first.')
        major=match[1].decode()
    base=project/'.opencode'
    dest=base/'skills'
    worker=base/'agents'/'vfl-auditor.md'
    template=ROOT/'vfl-workflow'/'assets'/('worker-v'+major+'.md')
    for path in [base,dest,worker.parent]:
        if path.is_symlink():
            raise ValueError('Check symlink before installing: '+str(path))
    additions=[]
    for name in NAMES:
        src,target=ROOT/name,dest/name
        if not (src/'SKILL.md').is_file():
            raise ValueError('Missing skill: '+name)
        if target.is_symlink() or target.exists():
            if not target.is_symlink() and src==target:
                continue
            raise ValueError('Existing skill, use a clean project or move old version first: '+str(target))
        for other in ('.agents','.claude'):
            if (project/other/'skills'/name).exists():
                raise ValueError('Duplicate skill found in '+other+'/skills/'+name)
        additions.append((src,target))
    if worker.is_symlink() or (worker.exists() and worker.read_bytes()!=template.read_bytes()):
        raise ValueError('Existing agent conflicts: '+str(worker))
    print('OpenCode v'+major,'skills:',dest,'worker:',worker)
    if args.check:
        return
    worker.parent.mkdir(parents=True,exist_ok=True)
    if not worker.exists():
        with worker.open('xb') as f:
            f.write(template.read_bytes())
    for src,target in additions:
        shutil.copytree(src,target,ignore=shutil.ignore_patterns('tests','__pycache__','*.pyc','.DS_Store'))
    print('Installed. Start OpenCode from',project)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
