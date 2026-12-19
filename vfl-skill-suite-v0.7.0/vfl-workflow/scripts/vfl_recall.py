"""0.7.0 additive retrieval. Never modifies parsing or decides semantic outcomes."""
from collections import Counter, defaultdict
from collections import deque
import hashlib
import re
import unicodedata

from vfl_index import behaviors, conditions, norm, OPPOSITES
from vfl_packets import make_view, measure, byte_limit, packs
from vfl_data import js, write_json

# Only explicit descriptions of confirmed testpoints. Treat a lexical match as a lead.
ID = r'[a-zA-Z_][a-zA-Z0-9_]*(?:\[[0-9:]+\])?(?:\.[a-zA-Z_][a-zA-Z0-9_]*(?:\[[0-9:]+\])?)*'
TOKEN = re.compile(ID)
PREFIX = re.compile(r'^\s*(?:if\s+|when\s+|当\s*|若\s*).+?(?:\bthen\b|则|时|[,;，；:：])',re.I)
VALUE = r"(?:-?0x[\da-f]+|-?0b[01]+|\d+'[bdho][a-f0-9_xz]+|-?\d+(?:\.\d+)?|[a-z_][a-z_0-9.]*)"
FIELD = re.compile(r'(?<![a-zA-Z0-9_.])('+ID+r'|返回码|错误码|响应码|应答码|复位值|延迟|时延|位宽|周期数|返回值)\s*'
                   r'(?:应当|应该|应|必须|预期|期望|shall\s+|must\s+)?\s*(==|=>|<=|>=|!=|=|:|<|>|为|是|等于|不超过|至少|is\b|be\b)\s*'
                   r'('+VALUE+r'(?:\s*(?:\.\.|~|至)\s*'+VALUE+r')?)',re.I)
DURATION = re.compile(r'(\d+)\s*(?:个\s*)?(cycles?\b|clks?\b|时钟周期|周期|ns\b|us\b|ms\b)',re.I)
LEGACY = re.compile(r'\b(?:legacy|deprecated|obsolete|old|removed|v\d+(?:\.\d+)*)\b|历史|废弃|弃用|旧版|原版本|已删除',re.I)
SKIP=set('if then when else and from shall must should is be only read write check verify expected result test reset clock signal register field value transaction return response data output input port channel for to of the as a on off at in after before by cycles cycle within access mode cfg and or not valid invalid enable disable enabled disabled allow allowed forbid forbidden accept reject stall no assert deassert high low set clear can cannot may ro rw wo'.split())
MAP={'响应码':'response_code','应答码':'response_code','返回码':'response_code','resp_code':'response_code',
     '错误码':'error_code','err_code':'error_code','复位值':'reset_value','返回值':'return_value',
     '延迟':'latency','时延':'latency','位宽':'width','周期数':'cycles'}
OPS={'==':'=','为':'=','是':'=','等于':'=','is':'=','be':'=','不超过':'<=','至少':'>='}
ACTIVITY=[('access',r'只读|(?<![a-z_])ro\b|read.only','ro'),
          ('access',r'读写|(?<![a-z_])rw\b|read.write','rw'),
          ('access',r'只写|(?<![a-z_])wo\b|write.only','wo'),
          ('level',r'拉高|置位|置高|高电平|\bassert\b|\bhigh\b','high'),
          ('level',r'拉低|清零|置低|低电平|\bdeassert\b|\blow\b','low'),
          ('permit',r'拒绝写|不可写|只读|不允许写|禁止写|\bwrite.protect','no'),
          ('permit',r'(?<!不)可写|(?<!不)允许写','yes')]
LABELS={'conflict':'预期差异','duplicate':'语义重复','legacy':'版本或历史差异',
        'sample':'截断区域抽样','exact':'同文','uncertain':'条件或归属待核实'}


def pair(a,b):
    return (a,b) if a<b else (b,a)


def scope(r):
    return (r['source_refs'][0]['sheet'],r.get('parent_key'))


def features(r,aliases):
    text=unicodedata.normalize('NFKC',r['text']).strip()
    condition,complete=conditions(dict(r,text=text))
    condition=tuple(sorted((k.casefold(),v.casefold()) for k,v in condition.items()))
    body=PREFIX.sub('',text,count=1)
    matches=list(FIELD.finditer(body))
    excluded={m[1].casefold() for m in matches}
    excluded.update(m[3].casefold() for m in matches)
    def canonical(t):
        return aliases.get(t.casefold(),t.casefold())
    names=[]
    for m in TOKEN.finditer(body):
        token=m[0].casefold()
        if token in SKIP or token in excluded or token.startswith(('0x','0b')) or (m.start() and body[m.start()-1].isdigit()):
            continue
        if '_' in token or '.' in token or any(c.isdigit() for c in token) or m[0].isupper() or token in aliases:
            name=canonical(token)
            if name not in names:
                names.append(name)
    for term,target in aliases.items():
        if not term.isascii() and term in body.casefold() and target not in names:
            names.append(target)
    facts=set()
    for m in matches:
        field=canonical(m[1])
        attr=MAP.get(field,field)
        op=m[2].casefold()
        value=OPS.get(op,op)+re.sub(r'\s+','',m[3].casefold())
        if '.' in field:
            obj,attr=field.rsplit('.',1)
            facts.add((canonical(obj),MAP.get(attr,attr),value))
        else:
            for obj in names[:3] or [field]:
                facts.add((obj,attr if obj!=field else 'value',value))
    actions=behaviors(body)
    for obj in names[:3]:
        for pos,neg in OPPOSITES:
            for term in (pos,neg):
                if term in actions:
                    facts.add((obj,pos+'/'+neg,term))
        for attr,pattern,value in ACTIVITY:
            if re.search(pattern,body,re.I):
                facts.add((obj,attr,value))
        for number,unit in DURATION.findall(body):
            facts.add((obj,'timing',number+(unit.lower() if unit.lower() in ('ns','ms','us') else 'cycles')))
        for verb,pattern in [('read',r'读取|读操作|\bread\b'),('write',r'写入|写操作|\bwrite\b')]:
            if re.search(pattern,body,re.I):
                facts.add((obj,'operation:'+verb,verb))
    return condition,complete,sorted(facts),bool(LEGACY.search(text))


def gap_index(gaps):
    # Reverse queries and other retrieval lanes can already cover the same edge.
    events=Counter()
    omitted=defaultdict(int)
    bits={'B':1,'C':2,'D':4}
    for gap in gaps:
        reason=gap['reason']
        lane=gap['lane']
        events[lane+' '+reason]+=1
        if 'top_k' in reason:
            head,*tail=gap['record_keys']
            for b in tail:
                if head!=b:
                    omitted[pair(head,b)] |= bits[lane]
    return dict(events),omitted


def _group_hits(groups,links):
    index=defaultdict(set)
    for i,g in enumerate(groups):
        for k in g['members']:
            index[k].add(i)
    for a,b in links:
        for i in index.get(a,set()) & index.get(b,set()):
            g=groups[i]
            if g['kind']=='conflict' and g['members'][a]==g['members'][b]:
                continue
            yield i,a,b


def scan(records,edges,gaps,aliases=None):
    base={(a,b) for _,a,b in edges}
    tp={k:r for k,r in records.items() if r.get('role')=='testpoint' and r.get('role_status')=='confirmed'}
    names={t.casefold():obj.casefold() for obj,terms in (aliases or {}).get('confirmed',{}).items()
           for t in [obj]+terms}
    events,omitted=gap_index(gaps)
    sig=defaultdict(lambda:defaultdict(dict))
    texts=defaultdict(list)
    legacy=set()
    indexed=set()
    ambiguous=set()
    for k,r in tp.items():
        cond,known,facts,old=features(r,names)
        if old:
            legacy.add(k)
        if not known or r.get('parent_status')!='confirmed':
            ambiguous.add(k)
        if facts:
            indexed.add(k)
        if r['text'].strip():
            texts[scope(r),norm(r['text'])].append(k)
        for obj,attr,value in facts:
            sig[obj,attr][cond].setdefault(k,set()).add(value)
    groups=[]
    proposals={}
    def propose(a,b,route,why,obj,attr,priority):
        ab=pair(a,b)
        if a==b or ab in base:
            return
        cross=scope(tp[a])!=scope(tp[b])
        is_old=(a in legacy)!=(b in legacy)
        if is_old and route in ('duplicate','uncertain'):
            route='legacy'
            priority=min(priority,1)
        score=(priority,not is_old,not cross,route,obj,attr)
        if ab not in proposals or score<proposals[ab][0]:
            proposals[ab]=(score,dict(keys=ab,route=route,object=obj,attribute=attr,
                     reason=why,cross_branch=cross,legacy_hint=is_old,from_topk=ab in omitted,
                     uncertain=a in ambiguous or b in ambiguous))
    def group(kind,obj,attr,cond,values):
        groups.append(dict(kind=kind,object=obj,attribute=attr,condition=list(cond),members=values))
    for members in texts.values():
        if len(members)>1:
            group('exact','','',(),dict.fromkeys(members,'same'))
    # Value partitions keep common objects linear. A comparison between two
    # multiple-value clauses still requires the reviewer to inspect both texts.
    for (obj,attr),bycond in sorted(sig.items()):
        for cond,values in sorted(bycond.items()):
            parts=defaultdict(list)
            labels={}
            for k,items in values.items():
                label=js(sorted(items))
                parts[label].append(k)
                labels[k]=label
            if len(parts)>1:
                group('conflict',obj,attr,cond,labels)
            for label,members in parts.items():
                if len(members)>1:
                    group('duplicate',obj,attr,cond,dict.fromkeys(members,label))
        # Unknown or partially specified conditions can overlap a more specific one.
        # Index a bounded selection per condition key/value; never expand all pairs.
        coarse=defaultdict(list)
        for cond in bycond:
            for component in cond:
                coarse[component].append(cond)
        for cond,values in bycond.items():
            if not cond:
                continue
            targets=[()] if () in bycond else []
            for item in cond:
                pool=coarse[item]
                targets.extend(pool[:2]+pool[-2:])
            for other in sorted(set(targets)):
                if cond==other:
                    continue
                if any(k in dict(other) and dict(other)[k]!=v for k,v in cond):
                    continue
                a=next(iter(values))
                b=next(reversed(bycond[other]))
                propose(a,b,'uncertain','部分条件重合或缺失，需检查例外与继承',obj,attr,3)
    # Track actual baseline comparisons for each group; co-presence is not a receipt.
    matched=[set() for _ in groups]
    for i,a,b in _group_hits(groups,base):
        matched[i].update((a,b))
    for i,g in enumerate(groups):
        seen=matched[i]
        g['baseline_members']=len(seen)
        if g['kind']=='exact':
            # The original star may be centred in another scope.
            ids=list(g['members'])
            if not seen:
                propose(ids[0],ids[-1],'duplicate','本分支同文组尚无直接比较','','text',1)
            continue
        vals=g['members']
        kind=g['kind']
        # Keep first and last representatives from distinct scopes, and unique values.
        partitions=defaultdict(list)
        for k,v in vals.items():
            partitions[v].append(k)
        if kind=='conflict':
            ordered=sorted(partitions,key=lambda v:(-len(partitions[v]),v))
            anchor=partitions[ordered[0]]
            missing_anchor=next((k for k in anchor if k not in seen),None)
            for value in ordered[1:]:
                other=partitions[value]
                if all(k in seen for k in other) and missing_anchor is None:
                    continue
                left=missing_anchor or anchor[0]
                right=next((k for k in reversed(other) if k not in seen),other[-1])
                why='同对象同属性出现不同预期，核实条件、版本和取值'
                propose(left,right,kind,why,g['object'],g['attribute'],0 if not seen and g['condition'] else 1)
        else:
            keys=list(vals)
            missing=[k for k in keys if k not in seen]
            if missing:
                left=missing[0]
                right=next((k for k in reversed(keys) if scope(tp[k])!=scope(tp[left])),keys[-1])
                if right==left:
                    right=keys[0]
                propose(left,right,kind,'对象、属性与预期一致，核对是否重复或仅范围不同',
                        g['object'],g['attribute'],1 if not seen else 2)
        if legacy and any(k in legacy for k in vals):
            old=next(k for k in vals if k in legacy)
            new=next((k for k in reversed(vals) if k not in legacy),None)
            if new:
                propose(old,new,'legacy','同一对象存在版本或遗留标识，核对适用范围',g['object'],g['attribute'],1)
    # Sample uncovered Top-K edges, stratified by retrieval lane and branch.
    # Hash order avoids a preference for the first rows in a large group.
    pools=defaultdict(list)
    covered=base.intersection(omitted)
    for (a,b),bits in omitted.items():
        if (a,b) in base or (a,b) in proposals:
            continue
        lane='D' if bits&4 else 'B' if bits&1 else 'C'
        pools[lane,scope(tp[a])!=scope(tp[b])].append((a,b))
    for rows in pools.values():
        rows.sort(key=lambda t:hashlib.blake2b(('/'.join(t)).encode(),digest_size=8).digest())
    samples=[]
    quota=max(1,len(edges)//100)
    while len(samples)<quota:
        before=len(samples)
        for lane,cross in sorted(pools,reverse=True):
            if pools[lane,cross] and len(samples)<quota:
                a,b=pools[lane,cross].pop()
                samples.append(dict(keys=(a,b),route='sample',object='',attribute='',reason='原截断区分层抽样 '+lane,
                      cross_branch=cross,legacy_hint=False,from_topk=True,uncertain=a in ambiguous or b in ambiguous))
        if len(samples)==before:
            break
    # Within a priority tier, give each object an opportunity before its next lead.
    tiers=defaultdict(lambda:defaultdict(deque))
    for key in sorted(proposals,key=lambda k:(proposals[k][0],k)):
        score,item=proposals[key]
        tiers[score[0]][item['object']].append(item)
    ranked=[]
    for tier in sorted(tiers):
        buckets=deque(tiers[tier].values())
        while buckets:
            bucket=buckets.popleft()
            ranked.append(bucket.popleft())
            if bucket:
                buckets.append(bucket)
    queue=[]
    # Reserve one in ten positions for a blind spot, never ahead of the first risk.
    samples=deque(samples)
    for i in range(0,len(ranked),9):
        queue.extend(ranked[i:i+9])
        if samples:
            queue.append(samples.popleft())
    queue.extend(samples)
    return dict(groups=groups,proposals=queue,stats=dict(events_by_reason=events,topk_unique=len(omitted),
                topk_in_base=len(covered),topk_outside_base=len(omitted)-len(covered),
                non_pair_events=sum(v for label,v in events.items() if 'top_k' not in label),
                testpoints=len(tp),structured_tp=len(indexed),condition_or_parent_unknown=len(ambiguous),
                objects=len({obj for obj,attr in sig}),baseline_pairs=len(edges)))


def allocate(records,local,edges,p,recall):
    """Freeze old units and add explicit comparisons to spare slots, then bounded new jobs."""
    locals_=list(packs(records,'local',local,p))
    jobs=list(packs(records,'pair',edges,p))
    base_pair=len(jobs)
    base=len(locals_)+base_pair
    cap=base_pair//20
    slots=min(p['pair_items'],(p['output_tokens']-128)//p['output_per_item'])
    limit=byte_limit(p)
    queue=recall['proposals']
    for row in queue:
        row.update(unit=None,waiting='budget')
    extra=[]
    index=0

    def fit(original):
        nonlocal index
        count=min(slots-len(original),len(queue)-index)
        if count<=0:
            return None
        candidates=[('P%06d'%(len(edges)+len(extra)+i+1),*row['keys'])
                    for i,row in enumerate(queue[index:index+count])]
        # Sizes are monotone for growing prefixes. Never truncate long evidence.
        lo,hi=0,count
        best=None
        while lo<hi:
            n=hi if lo==0 and hi==count else (lo+hi+1)//2
            view=make_view(records,'pair',original+candidates[:n])
            size=measure(view,p)
            if size<=limit:
                best=(view,size)
                lo=n
            else:
                hi=n-1
        if best:
            for row,u in zip(queue[index:index+lo],candidates):
                row.update(unit=u[0],waiting=None)
            extra.extend(candidates[:lo])
            index+=lo
        return best

    def skip_large():
        nonlocal index
        while index<len(queue):
            item=queue[index]
            packet=make_view(records,'pair',[('P%06d'%(len(edges)+len(extra)+1),*item['keys'])])
            if measure(packet,p)<=limit:
                break
            item['waiting']='oversize'
            index+=1

    skip_large()
    for j in reversed(range(base_pair)):
        if index>=len(queue):
            break
        view,size=jobs[j]
        if size>=limit or len(view['units'])>=slots:
            continue
        combined=fit(view['units'])
        if combined:
            jobs[j]=combined
            skip_large()
    while index<len(queue) and len(jobs)-base_pair<cap:
        combined=fit([])
        if not combined:
            raise ValueError('supplement exceeds byte budget after preflight')
        jobs.append(combined)
        skip_large()
    stats=recall['stats']
    added=len(jobs)-base_pair
    restored=sum(1 for row in queue if row['unit'] and row['from_topk'])
    fingerprint=hashlib.sha256()
    for items in (local,edges):
        for unit in items:
            fingerprint.update(js(unit).encode())
    stats.update(base_local_batches=len(locals_),base_pair_batches=base_pair,base_batches=base,
                 base_unit_sha256=fingerprint.hexdigest(),cap_batches=cap,added_batches=added,
                 planned_batches=base+added,added_pct=round(added*100/max(1,base),3),
                 added_pairs=len(extra),topk_supplemented=restored,
                 topk_still_outside=stats['topk_outside_base']-restored,
                 high_risk=sum(r['route']!='sample' for r in queue),
                 unassigned_high_risk=sum(1 for r in queue if not r['unit'] and r['route']!='sample'),
                 sample_pairs=sum(1 for r in queue if r['unit'] and r['route']=='sample'))
    return locals_+jobs,extra


def coverage(recall,records,pairs,compared,flagged,progress,out,gaps):
    stats=recall['stats']
    groups=recall['groups']
    proposals=recall['proposals']
    route_counts={}
    preview=[]
    def refs(keys):
        return [{'sheet':r['sheet'],'coordinate':r['coordinate']} for k in keys
                for r in records[k]['source_refs']]
    scheduled={r['unit']:tuple(r['keys']) for r in proposals if r['unit']}
    if len(scheduled)!=stats['added_pairs'] or any(pairs.get(u)!=ab for u,ab in scheduled.items()):
        raise ValueError('supplement evidence does not match planned endpoints')
    for r in proposals:
        u=r['unit']
        route=r['route']
        counts=route_counts.setdefault(route,dict(generated=0,scheduled=0,reviewed=0,flagged=0,unassigned=0))
        counts['generated']+=1
        counts['scheduled']+=int(bool(u))
        counts['unassigned']+=int(not u)
        counts['reviewed']+=int(u in compared)
        counts['flagged']+=int(u in flagged)
        r.update(reviewed=u in compared,flagged=u in flagged,sources=refs(r['keys']),label=LABELS[route])
    for r in sorted(proposals,key=lambda r:(r['route']=='sample',bool(r['unit']),not r['flagged'],r['reviewed']))[:8]:
        preview.append(r)
    units={ab:u for u,ab in pairs.items()}
    if len(units)!=len(pairs):
        raise ValueError('duplicate endpoints in plan')
    planned=[set() for _ in groups]
    done=[set() for _ in groups]
    events,omitted=gap_index(gaps)
    if events!=stats['events_by_reason'] or len(omitted)!=stats['topk_unique']:
        raise ValueError('retrieval gap ledger mismatch')
    topk_reviewed=sum(units.get(ab) in compared for ab in omitted)
    if sum(ab not in units for ab in omitted)!=stats['topk_still_outside']:
        raise ValueError('unassigned Top-K count mismatch')
    if out:
        with (out/'topk-unassigned.jsonl').open('w',encoding='utf-8') as f:
            for ab,mask in omitted.items():
                if ab not in units:
                    lanes=[lane for bit,lane in [(1,'B'),(2,'C'),(4,'D')] if mask&bit]
                    print(js(dict(keys=ab,lanes=lanes)),file=f)
    del omitted
    for g in groups:
        g.update(planned_pairs=0,reviewed_pairs=0)
    for i,a,b in _group_hits(groups,units):
        planned[i].update((a,b))
        groups[i]['planned_pairs']+=1
        if units[a,b] in compared:
            done[i].update((a,b))
            groups[i]['reviewed_pairs']+=1
    breakdown={}
    objects=set()
    scheduled_objects=set()
    reviewed_objects=set()
    for i,g in enumerate(groups):
        entry=breakdown.setdefault(g['kind'],dict(groups=0,base_represented=0,planned=0,reviewed=0,
                     memberships=0,reviewed_memberships=0,possible_pairs=0,planned_pairs=0,reviewed_pairs=0))
        entry['groups']+=1
        entry['base_represented']+=int(bool(g['baseline_members']))
        entry['planned']+=int(bool(planned[i]))
        entry['reviewed']+=int(bool(done[i]))
        n=len(g['members'])
        possible=n*(n-1)//2
        if g['kind']=='conflict':
            possible-=sum(v*(v-1)//2 for v in Counter(g['members'].values()).values())
        entry['memberships']+=n
        entry['reviewed_memberships']+=len(done[i])
        g.update(possible_pairs=possible,planned_members=sorted(planned[i]),reviewed_members=sorted(done[i]),
                 sources={k:refs([k]) for k in g['members']})
        for key in ('possible_pairs','planned_pairs','reviewed_pairs'):
            entry[key]+=g[key]
        if g['object']:
            objects.add(g['object'])
            if planned[i]:
                scheduled_objects.add(g['object'])
            if done[i]:
                reviewed_objects.add(g['object'])
    leaves=sum(progress['batches'].values())-progress['batches'].get('split',0)
    by_branch=Counter()
    for u,(a,b) in pairs.items():
        if scope(records[a])!=scope(records[b]):
            by_branch['planned']+=1
            by_branch['reviewed']+=int(u in compared)
    result=dict(**stats,version='0.7.0',retrieval_events=progress['retrieval_limits'],routes=route_counts,
                actual_leaf_batches=leaves,splits=progress['batches'].get('split',0),
                groups=breakdown,comparable_objects=len(objects),planned_objects=len(scheduled_objects),
                reviewed_objects=len(reviewed_objects),cross_branch=dict(by_branch),
                scheduled_pairs=len(pairs),reviewed_pairs=len(compared),topk_reviewed=topk_reviewed,
                reviewed_supplements=len(scheduled.keys() & compared),
                reviewed_high_risk=sum(v['reviewed'] for k,v in route_counts.items() if k!='sample'),
                preview=preview,semantic_recall_verified=False,
                notice='组覆盖表示至少一对有有效回执。成员和关系按组计次，组间可能重叠。抽样和高风险线索均需人工判断，未知组合未枚举。')
    if out:
        write_json(out/'retrieval-coverage.json',result)
        for name,rows in [('supplements',proposals),('risk-groups',groups)]:
            with (out/(name+'.jsonl')).open('w',encoding='utf-8') as f:
                for row in rows:
                    f.write(js(row)+'\n')
    return result
