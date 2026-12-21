"""Secondary index for text findings. No changes to evidence, grades or count."""
from collections import defaultdict,Counter
import re
from vfl_data import digest

TOPICS=[
    ('预期或判定标准',r'预期|期望|判定标准|通过标准|expected|pass criteria'),
    ('条件或范围',r'条件|前提|场景|边界|范围|condition|boundary'),
    ('对象或指代',r'指代|主体|对象不|代词|对象缺|referent'),
    ('量纲或单位',r'单位|量纲|计量|units?\b'),
    ('可观测性',r'可观测|检查点|如何验证|观测点|observable'),
    ('措辞或拼写',r'错字|拼写|标点|语法|措辞|typo'),
]


def classify(reason):
    hits=[name for name,pat in TOPICS if re.search(pat,reason,re.I)]
    return hits[0] if len(hits)==1 else None


def collect(findings,records):
    index={r['record_key']:r for r in records}
    all_text=[f for f in findings if f['type']=='text_anomaly']
    scopes=defaultdict(list)
    repeats=defaultdict(list)
    for f in all_text:
        for k in sorted(set(f['record_keys'])):
            repeats[(k,f['status'],f['priority'],f['reason'])].append(f['finding_key'])
    for f in all_text:
        keys=sorted(f['record_keys'])
        parents={(index[k]['source_refs'][0]['sheet'],index[k].get('reading_group_key') or index[k].get('parent_key'),
                  index[k]['role']) for k in keys}
        if len(parents)==1 and next(iter(parents))[1]:
            branch=next(iter(parents))
        else:
            branch=tuple(keys)
        reason=f['reason'].strip()
        if len(keys)>1 and branch==tuple(keys):
            # Cross-branch pairs can repeatedly report one endpoint. Keep both sides
            # in every finding and require identical reason, priority, and status.
            ref=max(keys,key=lambda k:len(repeats[(k,f['status'],f['priority'],f['reason'])]))
            if len(repeats[(ref,f['status'],f['priority'],f['reason'])])>1:
                branch=('shared',ref,f['reason'])
        topic=classify(reason)
        # Preserve numbers, signs, negation, and different grades. Topic matches are reading aids only.
        scopes[(branch,f['status'],f['priority'],topic,reason if topic is None else None)].append(f)
    groups=[]
    for key,items in scopes.items():
        branch,status,priority,topic,_=key
        reasons=Counter(f['reason'] for f in items)
        shared=set.intersection(*(set(f['record_keys']) for f in items))
        basis='single' if len(items)==1 else 'same_reason' if len(reasons)==1 else 'topic_only'
        groups.append(dict(id=digest(key)[:16],basis=basis,topic=topic or '其他文本意见',status=status,
            priority=priority,count=len(items),unique_reasons=len(reasons),common_evidence=sorted(shared),
            example=items[0]['reason'],members=[f['finding_key'] for f in items]))
    groups.sort(key=lambda g:(g['priority'],-g['count'],g['id']))
    assert Counter(x for g in groups for x in g['members'])==Counter(f['finding_key'] for f in all_text)
    return dict(total=len(all_text),count=len(groups),multi=sum(g['count']>1 for g in groups),
                same_reason=sum(g['basis']=='same_reason' for g in groups),
                topic_only=sum(g['basis']=='topic_only' for g in groups),groups=groups)
