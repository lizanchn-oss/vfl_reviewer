"""Small retrieval sensitivity experiment. This rule recognizes the two templates below only."""
import analyze as a
from vfl_index import conditions,discover
from tempfile import TemporaryDirectory
from pathlib import Path
from collections import defaultdict
import json,re
def supplement(rows):
    groups=defaultdict(list)
    for k,r in rows.items():
        if r['role']!='testpoint':
            continue
        cond,complete=conditions(r)
        obj=re.search(r'\b(port_[0-9]+)\b',r['text'])
        code=re.search(r'\bresponse_code\s*=\s*(0x[0-9A-Fa-f]+)',r['text'])
        if complete and obj and code:
            groups[(r['parent_key'],obj[1],tuple(sorted(cond.items())))].append((k,code[1]))
    return {tuple(sorted((k,l))) for members in groups.values() for k,x in members for l,y in members if k<l and x!=y}

def test(rec):
    sample=[(k,r) for k,r in rec.items() if r['role']=='testpoint'][:40]
    result=[]
    for idx in (0,4,9,12,15,19):
        rows=dict(list(rec.items())[:2])
        for n,(k,r) in enumerate(sample):
            value=idx if n==39 else n
            if n<20:
                text=f'if cfg={value} then port_0000 response_code=0x00; check the transaction response'
            else:
                text=f'当 cfg={value} 时，检查端口 port_0000 的应答字段 response_code=0xFF，确认返回数据'
            rows[k]=dict(r,text=text,record_key=k)
        target=tuple(sorted((sample[idx][0],sample[39][0])))
        extra=supplement(rows)
        assert extra=={target}
        out={'first_tp':idx,'second_tp':39}
        for top in (4,8):
            hits=discover(rows,config={'top_k':top})
            pairs={tuple(x['record_keys']) for x in hits['candidates']}
            out['k'+str(top)]=dict(target_scheduled=target in pairs,pairs=len(pairs),extra_pairs=len(extra-pairs),
                                  target_after=target in pairs|extra)
        result.append(out)
    return result
with TemporaryDirectory() as d:
    _,rec,*_=a.run(Path(d))
    print(json.dumps(test(rec),indent=2))
