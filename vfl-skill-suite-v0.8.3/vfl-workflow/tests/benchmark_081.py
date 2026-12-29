"""Simulate native file handoffs for the bilingual retrieval fixture, with the CLI search path empty."""
from collections import Counter
from threading import Barrier
from zipfile import ZipFile
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
from benchmark_recall_063 import build
from test_native_064 import read, execute, simulate, ROOT
from vfl_data import file_hash, js, write_json
from render_html import render


def benchmark(rows,host,example=None,baseline=None,fixture=None,parallel=None,level='deep',delivery='sync',compare081=False):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        dest=root/'skills'
        if baseline:
            with ZipFile(baseline) as f:
                f.extractall(dest)
        else:
            execute(ROOT/'install.py','--skills-dir',dest)
        script=dest/'vfl-workflow/scripts/vfl_native.py'
        source=(example or root)/('NATIVE-'+str(rows)+'.xlsx')
        if fixture is not None:
            binary,goals=fixture
            source.write_bytes(binary)
        else:
            goals=build(source,rows-3)
        sha=file_hash(source)
        run=root/'run'
        totals=Counter()
        waves=Counter()
        peak=per_task=first_groups=0
        groups=set()
        found=set()

        def work(path,phase,barrier):
            flags=[]
            if phase!='probe':
                Path(read(path)['started']).write_text('START')
                barrier.wait(timeout=30)
            for spec in read(path)['files']:
                if phase=='probe':
                    simulate(spec,phase)
                    continue
                item=read(spec['request'])
                assert 'PRIVATE_H' not in js(item)
                byid={r[0]:r[3] for r in item['records']}
                answer=dict(batch=spec['batch'],ok=[],issues=[])
                for u,*keys in item['units']:
                    pair=tuple(byid[k] for k in keys)
                    if pair not in goals:
                        answer['ok'].append(u)
                    else:
                        flags.append(pair)
                        kind=goals[pair]
                        answer['issues'].append(dict(unit=u,type=kind,status='definite' if level!='deep' else 'suspected',refs=keys,
                            reason='【合成回执】相同 cfg 下 response_code 的取值'+
                                   ('不同，核对适用条件。' if kind=='conflict' else '一致，核对验证意图。')))
                if 'checkpoints' in spec:
                    issues={x['unit']:x for x in answer['issues']}
                    for c in spec['checkpoints']:
                        rows=item['units'][c['first']-1:c['last']]
                        marks=''.join('!' if u[0] in issues else '.' for u in rows)
                        compact=[]
                        for i,(unit,*_) in enumerate(rows,1):
                            if unit in issues:
                                f=issues[unit]
                                compact.append([i,'C' if f['type']=='conflict' else 'D','D' if level!='deep' else 'S',f['reason']])
                        write_json(c['reply'],dict(batch=c['batch'],issues=compact,done=[[1,len(rows)]]))
            return flags

        extra=[]
        with ThreadPoolExecutor(max_workers=20) as pool:
            for _ in range(500):
                r=json.loads(execute(script,'--run',run,'--host',host,'--source',source,*(['--level',level,'--delivery',delivery] if not baseline or compare081 else []),*(['--parallel',str(parallel)] if parallel else []),*extra).stdout)
                if r['action']=='finished':
                    break
                assert r['action']=='delegate' and 1<=len(r['tasks'])<=20
                assert all(p not in groups for p in r['tasks'])
                groups.update(r['tasks'])
                phase=r['phase']
                extra=[] if phase=='probe' else ['--returned',*(r['groups'] if delivery=='async' else [str(r['wave'])])]
                if phase=='review' and not first_groups:first_groups=len(r['tasks'])
                if host=='codeagent':
                    assert all(set(a)=={'description','prompt','subagent_type'} and a['subagent_type']=='general' and
                               js(t) in a['prompt'] for a,t in zip(r['task_args'],r['tasks'],strict=True))
                peak=max(peak,len(r['tasks']))
                totals[phase]+=len(r['tasks'])
                waves[phase]+=1
                per_task=max(per_task,max(len(read(p)['files']) for p in r['tasks']))
                if not baseline:
                    d=r['dispatch']
                    assert d['calls']==d['wait_after_launching']==len(r['tasks'])
                    assert (d['mode']=='parallel_required')==(d['calls']>1)
                barrier=Barrier(len(r['tasks']))
                futures=[pool.submit(work,t,phase,barrier) for t in r['tasks']]
                for f in futures:
                    found.update(f.result())
            else:
                raise RuntimeError('unexpected loop')
        assert file_hash(source)==sha and r['all_scheduled_reviewed']
        assert r['native']['sample_total']==r['native']['sample_done']<=totals['audit']
        assert r['native']['differences']==0 and r['native']['review_groups']==totals['review']
        assert not r['recall']['unassigned_high_risk']
        planted={k for k,v in goals.items() if v=='conflict'}
        assert planted<=found,(level,len(planted-found))
        if level!='light':assert found==set(goals)
        report=read(run/'report/review.json')
        if level!='deep':
            assert not report['declared_review_complete']
            assert len(report['findings'])==len(planted if level=='light' else goals)
            assert r['native']['sample_total']==(0 if level=='light' else int(bool(goals)))
        assert not (run/'report/acp-turns.jsonl').exists()
        pairs=sorted(json.loads(line)['keys'] for line in (run/'report/links.jsonl').read_text().splitlines())
        if not baseline:
            timing=r['native']['timing']
            assert timing['overlap']==r['native']['parallel_waves'],timing
        assert r['native']['differences']==0
        if not baseline:
            assert not r['native']['performance']['retry_packets']
            assert r['native']['performance']['accepted_parts']==r['native']['performance']['attempted_parts']
        if example:
            import shutil
            out=example/'native-report'
            shutil.copytree(run/'report',out)
            f=out/'review.json'
            data=json.loads(f.read_text(encoding='utf-8').replace(str(source.resolve()),source.name).replace(str(run),'demo'))
            data['review_summary']['simulation']=True
            data['source']['file_name']=source.name+' · 模拟子代理回执 · 未使用公司模型'
            write_json(f,data)
            render(data,out/'review.html')
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(run/'state.sqlite3')) as db:
            audit=sorted((u,method) for payload,method in db.execute('SELECT payload,method FROM batches b JOIN audit_selection a ON a.batch=b.id') for u in json.loads(payload)['units'])
            base=sorted(u for payload, in db.execute('SELECT payload FROM batches') for u in json.loads(payload)['units'])
            max_group=max(sum(len(read(f['request'])['units']) for f in read(t)['files']) for t in (run/'native').glob('*/task.json'))
        return dict(rows=rows,host=host,level=level,first_groups=first_groups,planned_conflicts=len(planted & found),known_conflicts=len(planted),
            scope=r.get('scope'),findings=len(report['findings']),source_sha256=sha,version=('0.8.2' if compare081 else '0.8.0') if baseline else '0.8.3',
            all_unit_hash=hashlib.sha256(js(base).encode()).hexdigest(),audit_hash=hashlib.sha256(js(audit).encode()).hexdigest(),
            sampled=len(audit),max_group_units=max_group,performance=r['native'].get('performance'),saved_bytes=r['native'].get('context_bytes_saved'),memory_summary=r['native'].get('memory_summary'),
            reply_bytes=sum(x.stat().st_size for x in (run/'native').glob('*/*.reply.json')),pair_hash=hashlib.sha256(js(pairs).encode()).hexdigest(),timing=r['native'].get('timing'),simulated=True,host_cli_present=False,model_called=False,source_unchanged=True,
            wave_count=dict(waves),task_count=dict(totals),max_parallel=peak,max_packets_in_group=per_task,
            formal_batches=r['batches']['done'],scheduled_goals=len(found),known_goals=len(goals),
            coverage=r['coverage'],base_hash=r['recall']['base_unit_sha256'],audit_differences=r['native']['differences'])


if __name__=='__main__':
    example=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    if example:
        example.mkdir(exist_ok=True,parents=True)
    baseline=Path(sys.argv[2]) if len(sys.argv)>2 else None
    for n,host in [(100,'codeagent'),(200,'codeagent'),(250,'codeagent'),(300,'codeagent'),(300,'opencode'),(500,'codeagent'),(661,'codeagent'),(661,'opencode'),(5000,'codeagent')]:
        with TemporaryDirectory() as folder:
            path=Path(folder)/'fixed.xlsx'
            goals=build(path,n-3)
            fixture=(path.read_bytes(),goals)
        old=benchmark(n,host,baseline=baseline,fixture=fixture) if baseline else None
        new=benchmark(n,host,example if n==661 and host=='codeagent' else None,fixture=fixture)
        if old:
            assert old['source_sha256']==new['source_sha256']
            assert old['base_hash']==new['base_hash'] and old['pair_hash']==new['pair_hash']
            assert old['formal_batches']==new['formal_batches'] and all(old['coverage'][k]['reviewed']==new['coverage'][k]['reviewed'] for k in ('local','pair'))
            assert old['all_unit_hash']==new['all_unit_hash']
            assert old['audit_hash']==new['audit_hash'],(n,host,old['sampled'],new['sampled'])
        print(js(dict(current=new,previous=old)),flush=True)
