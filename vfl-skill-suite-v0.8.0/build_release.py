"""Build local release archives. Run without arguments for the install ZIP, then --complete with validation outputs."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
DEST=ROOT.parent/'outputs'/'vfl-0.8.0'
BASE='vfl-skill-suite-v0.8.0'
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
    manifest=dict(version='0.8.0',base='0.7.2',files={k:sha(p) for k,p in items.items()})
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
    runtime={k:p for k,p in source.items() if k in ('README.md','install.py','install_opencode.py','OpenCode-ACP.md') or k.startswith('vfl-') and '/tests/' not in k}
    skills={k:v for k,v in runtime.items() if k.startswith('vfl-')}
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
        items.update({name:DEST/name for name in [LEAN.name,SKILLS.name,'VALIDATION.md','tests.log',
            'native-benchmark.jsonl','native-tests.log','memory-scenarios.json','memory-stress-5000.json','progress-demo.jsonl','preview.log','smoke.log','fault-comparison.json','历史故障回放指南.md','replay-forward-070.json','objects-demo.json','incident-comparison.json','throttle-demo.json','parallel-comparison.jsonl','browser-checks.log','preview-short.log','comparison.json','回归对照.md','原生子代理使用指南.md','release-checks.log','coverage-comparison.json']})
        items['OpenCode-ACP.md']=ROOT/'OpenCode-ACP.md'
        for name in ('VALIDATION.md','coverage-comparison.json','native-benchmark.jsonl','vfl-skill-suite-v0.7.2-skills-only.zip'):
            items['baseline/vfl-0.7.2/'+name]=DEST.parent/'vfl-0.7.2'/name
        items['README.md']=ROOT/'README.md'
        build(FULL,items)
        (DEST/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.name+'\n' for p in (LEAN,SKILLS,FULL)),encoding='utf-8')
