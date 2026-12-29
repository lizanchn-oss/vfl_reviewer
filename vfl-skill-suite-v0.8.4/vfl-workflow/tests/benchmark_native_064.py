"""Simulate native file handoffs for the bilingual retrieval fixture, with the CLI search path empty."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
from benchmark_recall_063 import build
from test_native_064 import read, execute, simulate, ROOT
from vfl_data import file_hash, js, write_json
from render_html import render


def benchmark(rows,host,example=None):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        dest=root/'skills'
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

        def work(path,phase):
            flags=[]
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
                write_json(spec['reply'],answer)
            return flags

        with ThreadPoolExecutor(max_workers=2) as pool:
            for _ in range(500):
                r=json.loads(execute(script,'--run',run,'--parallel','2','--host',host,'--source',source).stdout)
                if r['action']=='finished':
                    break
                assert r['action']=='delegate' and 1<=len(r['tasks'])<=2
                assert all(p not in groups for p in r['tasks'])
                groups.update(r['tasks'])
                phase=r['phase']
                if host=='codeagent':
                    assert all(set(a)=={'description','prompt','subagent_type'} and a['subagent_type']=='general' and
                               js(t) in a['prompt'] for a,t in zip(r['task_args'],r['tasks'],strict=True))
                peak=max(peak,len(r['tasks']))
                totals[phase]+=len(r['tasks'])
                waves[phase]+=1
                per_task=max(per_task,max(len(read(p)['files']) for p in r['tasks']))
                futures=[pool.submit(work,t,phase) for t in r['tasks']]
                for f in futures:
                    found.update(f.result())
            else:
                raise RuntimeError('unexpected loop')
        assert file_hash(source)==sha and r['all_scheduled_reviewed']
        assert r['native']['sample_total']==r['native']['sample_done']==totals['audit']
        assert r['native']['differences']==0 and r['native']['review_groups']==totals['review']
        assert not r['recall']['unassigned_high_risk'] and found==set(goals)
        assert not (run/'report/acp-turns.jsonl').exists()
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
        return dict(rows=rows,host=host,simulated=True,host_cli_present=False,model_called=False,source_unchanged=True,
            wave_count=dict(waves),task_count=dict(totals),max_parallel=peak,max_packets_in_group=per_task,
            formal_batches=r['batches']['done'],scheduled_goals=len(found),known_goals=len(goals),
            coverage=r['coverage'],base_hash=r['recall']['base_unit_sha256'],audit_differences=r['native']['differences'])


if __name__=='__main__':
    example=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
    if example:
        example.mkdir(exist_ok=True,parents=True)
    for n,host in [(500,'codeagent'),(500,'opencode'),(5000,'codeagent')]:
        print(js(benchmark(n,host,example if n==500 and host=='codeagent' else None)),flush=True)
