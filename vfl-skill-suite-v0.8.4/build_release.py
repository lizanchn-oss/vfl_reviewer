"""Build local release archives. Run without arguments for the install ZIP, then --complete with validation outputs."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
DEST=ROOT.parent/'outputs'/'vfl-0.8.4'
BASE='vfl-skill-suite-v0.8.4'
LEAN=DEST/(BASE+'.zip')
SKILLS=DEST/(BASE+'-skills-only.zip')
FULL=DEST/(BASE+'-complete.zip')


def files(base):
    return {p.relative_to(base).as_posix():p for p in sorted(base.rglob('*'))
            if p.is_file() and p.suffix!='.pyc' and all(not k.startswith('.') and k!='__pycache__'
            for k in p.relative_to(base).parts)}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(dest,items):
    manifest=dict(version='0.8.4',base='0.8.3',files={k:sha(p) for k,p in items.items()})
    with ZipFile(dest,'w',ZIP_DEFLATED,compresslevel=9) as archive:
        for k,p in items.items():
            archive.write(p,k)
        archive.writestr('MANIFEST.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    with ZipFile(dest) as z:
        assert z.testzip() is None
        hashes=json.loads(z.read('MANIFEST.json'))['files']
        assert set(z.namelist())==set(hashes)|{'MANIFEST.json'}
        assert all(hashlib.sha256(z.read(k)).hexdigest()==v for k,v in hashes.items())
    print('Verified',dest.name,len(items),sha(dest))


if __name__=='__main__':
    DEST.mkdir(parents=True,exist_ok=True)
    source=files(ROOT)
    skills={k:p for k,p in source.items() if k.startswith('vfl-') and '/tests/' not in k}
    runtime=files(ROOT/'distribution')
    runtime.update({k:source[k] for k in ('install.py','install_opencode.py')})
    runtime.update({'skills/'+k:p for k,p in skills.items()})
    assert {'README.md','README.html','demo/review.html','docs/images/async-sequence.png'} <= runtime.keys()
    if '--complete' not in sys.argv:
        build(LEAN,runtime)
        build(SKILLS,skills)
    else:
        with ZipFile(SKILLS) as z:
            assert json.loads(z.read('MANIFEST.json'))['files']=={k:sha(p) for k,p in skills.items()}
        with ZipFile(LEAN) as z:
            assert json.loads(z.read('MANIFEST.json'))['files']=={k:sha(p) for k,p in runtime.items()}
        items={'source/'+BASE+'/'+k:p for k,p in source.items()}
        items.update({'demo/'+k:p for k,p in files(DEST/'demo').items()})
        required=['VALIDATION.md','native-benchmark.jsonl','tests.log','coverage-comparison.json',
                  'browser-checks.log','回归对照.md','原生子代理使用指南.md','release-checks.log']
        assert all((DEST/name).is_file() and (DEST/name).stat().st_size for name in required)
        items.update({p.name:p for p in sorted(DEST.iterdir()) if p.is_file() and not p.name.startswith('.')
                      and p.name not in ('SHA256SUMS.txt',FULL.name,'async-review.png','async-review.svg')
                      and 'Quickstart' not in p.name})
        items['OpenCode-ACP.md']=ROOT/'OpenCode-ACP.md'
        for name in ('VALIDATION.md','coverage-comparison.json','native-benchmark.jsonl','vfl-skill-suite-v0.8.3-skills-only.zip'):
            items['baseline/vfl-0.8.3/'+name]=DEST.parent/'vfl-0.8.3'/name
        items.update(runtime)
        build(FULL,items)
        releases=[LEAN,SKILLS,FULL,*sorted(DEST.glob('VFL-0.8.4-*.zip'))]
        (DEST/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.name+'\n' for p in releases),encoding='utf-8')
