"""Counterexamples and planning cost. No changes to the installed skill."""
import analyze as a
from vfl_index import discover
from vfl_packets import packs
from tempfile import TemporaryDirectory
from pathlib import Path
import itertools,json,collections
def candidates(rec,k):
    hits=discover({key:{**r,'record_key':key} for key,r in rec.items()},config={'top_k':k})
    return {tuple(x['record_keys']):x for x in hits['candidates']},len(hits['unreviewed'])
def count(profile,rec,bins):
    units=[('P%06d'%i,*key) for i,key in enumerate(bins,1)]
    batches=list(packs(rec,'pair',units,profile))
    return dict(pairs=len(units),pair_batches=len(batches),max_pair_bytes=max(b[1] for b in batches))
def canary(rec):
    parents={k:r for k,r in rec.items() if r['role']=='feature' and list(rec).index(k)<2}
    sample=list((k,r) for k,r in rec.items() if r['role']=='testpoint')[:40]
    result=[]
    for idx in (0,4,10,20,30,38):
        data=dict(parents)
        for n,(k,r) in enumerate(sample):
            value=idx if n==39 else n
            data[k]=dict(r,text=f'if cfg={value} then port_0000 response_code='+('0xFF' if n==39 else '0x00')+' transaction; 检查返回数据')
        target=tuple(sorted((sample[idx][0],sample[-1][0])))
        row={'rows':[idx+4,43]}
        for top in (4,8):
            hits,_=candidates(data,top)
            row[f'k{top}']=target in hits
            row[f'pairs_k{top}']=len(hits)
        result.append(row)
    return result
with TemporaryDirectory() as d:
    profile,rec,base,gaps,views=a.run(Path(d))
    baseline=count(profile,rec,base)
    higher,limitations=candidates(rec,8)
    def rank(pair):
        paths=higher[pair]['paths']
        return (0 if 'D' in paths else 1 if 'A' in paths else 2,*pair)
    k8=count(profile,rec,sorted(higher,key=rank))
    k8.update(gap_events=limitations,retained=len(set(base)&set(higher)))
    out=dict(baseline=baseline,top8=k8,local_batches=sum(v['kind']=='local' for v in views),numeric_response=canary(rec))
    print(json.dumps(out,indent=2))
