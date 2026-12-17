"""Build local release archives. Run without arguments for the install ZIP, then --complete with validation outputs."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
DEST=ROOT.parent/'outputs'/'vfl-0.6.3'
BASE='vfl-skill-suite-v0.6.3'
LEAN=DEST/(BASE+'.zip')
FULL=DEST/(BASE+'-complete.zip')


def files(base):
    return {p.relative_to(base).as_posix():p for p in sorted(base.rglob('*'))
            if p.is_file() and p.suffix!='.pyc' and all(not k.startswith('.') and k!='__pycache__'
            for k in p.relative_to(base).parts)}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(dest,items):
    manifest=dict(version='0.6.3',base='0.6.2',files={k:sha(p) for k,p in items.items()})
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
    runtime={k:p for k,p in source.items() if k in ('README.md','install_opencode.py') or k.startswith('vfl-') and '/tests/' not in k}
    if '--complete' not in sys.argv:
        build(LEAN,runtime)
    else:
        with ZipFile(LEAN) as z:
            assert json.loads(z.read('MANIFEST.json'))['files']=={k:sha(p) for k,p in runtime.items()}
        items={'source/'+BASE+'/'+k:p for k,p in source.items()}
        items.update({'demo/'+k:p for k,p in files(DEST/'demo').items()})
        items.update({name:DEST/name for name in [LEAN.name,'VALIDATION.md','benchmark.jsonl','benchmark-wide.jsonl','tests.log','smoke.log','acp-benchmark.jsonl','OpenCode使用指南.md','recall-benchmark.json','release-checks.log','preview.log','coverage-comparison.json']})
        for name in ('vfl-audit-0.5.30','vfl-large-0.5.30'):
            items.update({'baseline/'+name+'/'+k:p for k,p in files(DEST.parent/name).items()})
        for name in ('results.jsonl','smoke-results.json'):
            items['baseline/vfl-0.6.1-tuning/'+name]=DEST.parent/'vfl-0.6.1-tuning'/name
        for name in ('acp-benchmark.jsonl','coverage-comparison.json'):
            items['baseline/vfl-0.6.2/'+name]=DEST.parent/'vfl-0.6.2'/name
        items.update({'baseline/vfl-0.6.2-retrieval/'+k:p for k,p in files(DEST.parent/'vfl-0.6.2-retrieval').items()})
        items['README.md']=ROOT/'README.md'
        build(FULL,items)
        (DEST/'SHA256SUMS.txt').write_text(''.join(sha(p)+'  '+p.name+'\n' for p in (LEAN,FULL)),encoding='utf-8')
