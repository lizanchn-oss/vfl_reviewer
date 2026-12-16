"""Run 0.6.1 scheduling and receipt checks on synthetic data, without calling a model."""
import json, sys, hashlib
from pathlib import Path

wf=Path(sys.argv[1]).resolve()/'vfl-workflow'
sys.path.insert(0,str(wf/'tests'))
import benchmark_batch_060 as bench
from vfl_data import js
from vfl_packets import validate

folder=Path(__file__).resolve().parent
wide=json.loads((wf/'assets/batch-profile-wide.json').read_text())
def profile(out_k,kiB,loc,pair):
    return dict(wide,context_tokens=200000,reserved_tokens=40000,input_bytes=kiB*1024,
                output_tokens=out_k*1024,local_items=loc,pair_items=pair,timeout=600)
profiles={'wide':wide,'context-only':dict(wide,context_tokens=200000),
          '8k':profile(8,64,100,100),'16k':profile(16,64,128,200),
          '24k':profile(24,96,192,300),'32k':profile(32,112,256,400)}
original=bench.request
def observe(view,ident,p):
    body=original(view,ident,p)
    text='\n'.join(m['content'] for m in body['messages'])
    stats=extra[view['kind']]
    size=len(text.encode())
    stats['max_stdin']=max(stats['max_stdin'],size)
    stats['total_stdin']+=size
    stats['records_sent']+=len(view['records'])
    units=view['units']
    for u in units:
        h.update(js(u).encode())
    for step,field in [(0,'ok'),(10,'issues10'),(2,'issues50')]:
        # Length-only fixture, no comparison outcomes are inferred or reused.
        receipt={'batch':ident,'ok':[],'issues':[]}
        for i,(unit,*keys) in enumerate(units):
            if step and i%step==0:
                receipt['issues'].append(dict(unit=unit,type='conflict' if len(keys)==2 else 'text_anomaly',
                    status='suspected',refs=keys,reason='合成长度测试，需确认适用条件、对象范围与预期响应是否一致。'))
            else:
                receipt['ok'].append(unit)
        validate(view,ident,receipt)
        n=len(js(receipt).encode())
        stats[field+'_max_bytes']=max(stats.get(field+'_max_bytes',0),n)
        stats[field+'_sum_bytes']=stats.get(field+'_sum_bytes',0)+n
    return body
bench.request=observe
baseline=None
with (folder/'results.jsonl').open('w',encoding='utf-8') as out:
    for name,p in profiles.items():
        if name.endswith('k'):
            (folder/('profile-'+name+'.json')).write_text(json.dumps(p,indent=2)+'\n')
        extra={k:dict(max_stdin=0,total_stdin=0,records_sent=0) for k in ('local','pair')}
        h=hashlib.sha256()
        # Match the simulator's model label for exact reproduction of the CLI pack limits.
        r=bench.experiment(5000,{**p,'model':'cli:opencode:internal/test'})
        r.update(name=name,stdin_and_reply=extra,unit_hash=h.hexdigest())
        if baseline is None:
            baseline=r['unit_hash']
        assert baseline==r['unit_hash']
        out.write(js(r)+'\n')
        out.flush()
        print(name,*[r['jobs'][k]['jobs'] for k in extra],sum(s['total_stdin'] for s in extra.values()),
              max(s['max_stdin'] for s in extra.values()),r['retrieval_limits'],flush=True)
