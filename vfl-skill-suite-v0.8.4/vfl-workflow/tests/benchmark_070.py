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


def benchmark(rows,host,example=None,baseline=None):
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
        goals=build(source,rows-3)
        sha=file_hash(source)
        run=root/'run'
        totals=Counter()
        waves=Counter()
        peak=per_task=0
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
                        answer['issues'].append(dict(unit=u,type=kind,status='suspected',refs=keys,
                            reason='【合成回执】相同 cfg 下 response_code 的取值'+
                                   ('不同，核对适用条件。' if kind=='conflict' else '一致，核对验证意图。')))
                if baseline:
                    write_json(spec['reply'],answer)
                else:
                    issues={x['unit']:x for x in answer['issues']}
                    for c in spec['checkpoints']:
                        rows=item['units'][c['first']-1:c['last']]
                        marks=''.join('!' if u[0] in issues else '.' for u in rows)
                        compact=[]
                        for i,(unit,*_) in enumerate(rows,1):
                            if unit in issues:
                                f=issues[unit]
                                compact.append([i,'C' if f['type']=='conflict' else 'D','S',f['reason']])
                        write_json(c['reply'],dict(batch=c['batch'],marks=marks,issues=compact))
            return flags

        extra=[]
        with ThreadPoolExecutor(max_workers=20) as pool:
            for _ in range(500):
                r=json.loads(execute(script,'--run',run,'--host',host,'--source',source,*extra).stdout)
                if r['action']=='finished':
                    break
                assert r['action']=='delegate' and 1<=len(r['tasks'])<=(3 if baseline else 20)
                assert all(p not in groups for p in r['tasks'])
                groups.update(r['tasks'])
                phase=r['phase']
                extra=[] if baseline or phase=='probe' else ['--returned',str(r['wave'])]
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
        assert r['native']['sample_total']==r['native']['sample_done']==totals['audit']
        assert r['native']['differences']==0 and r['native']['review_groups']==totals['review']
        assert not r['recall']['unassigned_high_risk'] and found==set(goals)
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
        return dict(rows=rows,host=host,version='0.6.6' if baseline else '0.7.0',performance=r['native'].get('performance'),saved_bytes=r['native'].get('context_bytes_saved'),memory_summary=r['native'].get('memory_summary'),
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
        old=benchmark(n,host,baseline=baseline) if baseline else None
        new=benchmark(n,host,example if n==661 and host=='codeagent' else None)
        if old:
            assert old['base_hash']==new['base_hash'] and old['pair_hash']==new['pair_hash']
            assert old['formal_batches']==new['formal_batches'] and all(old['coverage'][k]['reviewed']==new['coverage'][k]['reviewed'] for k in ('local','pair'))
        print(js(dict(current=new,previous=old)),flush=True)
