"""Group existing comparisons by evidence. Keep the original endpoints and full context."""
from collections import Counter
from vfl_recall import features
from vfl_packets import measure,byte_limit,make_view,validate
from vfl_index import norm

def classify(row):
    conditions,known,facts,legacy=features(row,{})
    return {f[:2]:f[2] for f in facts},conditions,known,legacy,norm(row['text'])


def grouping(a,b,cache):
    left,cond,known,old,text=cache[a]
    right,other,certain,legacy,peer=cache[b]
    shared=sorted(left.keys() & right.keys())
    changed=[k for k in shared if left[k]!=right[k]]
    anchor=(changed or shared or [(a,'')])[0]
    # The labels are lexical observations only. They never assign ok or a finding.
    tag=('version' if old or legacy else 'values' if changed else 'same_text' if text and text==peer
         else 'condition' if shared and (cond!=other or not known or not certain)
         else 'object' if shared else 'open')
    return (tag,anchor,a,b)


def regroup(records,jobs,p,options):
    local=[j for j in jobs if j[0]['kind']=='local']
    pairs=[j for j in jobs if j[0]['kind']=='pair']
    units=[u for view,_ in pairs for u in view['units']]
    cache={k:classify(records[k]) for k in {key for u in units for key in u[1:]}}
    keys={u[0]:grouping(*u[1:],cache) for u in units}
    options['focus_counts']=dict(Counter(k[0] for k in keys.values()))
    def ordered(us):
        return sorted(us,key=lambda u:keys[u[0]])
    # Try alternate packing only if it fits every original budget and reduces repeated context.
    def repartition(us):
        i=0
        for v,_ in pairs:
            n=len(v['units'])
            view=make_view(records,'pair',us[i:i+n])
            yield view,measure(view,p)
            i+=n
    trial=list(repartition(ordered(units)))
    old=sum(n for _,n in pairs)
    new=sum(n for _,n in trial)
    use=new<=old and all(n<=byte_limit(p) for _,n in pairs+trial)
    if use:
        pairs=trial
    else:
        for view,_ in pairs:
            view['units']=ordered(view['units'])
    options['context_bytes_saved']=old-new if use else 0
    if Counter(map(tuple,units))!=Counter(tuple(u) for v,_ in pairs for u in v['units']):
        raise ValueError('regrouping changed comparison set')
    return local+pairs


def subset(view,units):
    # Local cross-record evidence must remain visible on retries.
    if view['kind']=='local':
        return dict(view,units=units)
    keys=list(dict.fromkeys(k for u in units for k in u[1:]))
    rows={r[0]:r for r in view['records']}
    seen=set(keys)
    for k in keys:
        parent=rows[k][1]
        if parent and parent not in seen:
            seen.add(parent)
            keys.append(parent)
    return dict(view,units=units,records=[rows[k] for k in keys])


def focus(view):
    if view['kind']=='local':
        return []
    cache={r[0]:classify(dict(text=r[4])) for r in view['records']}
    groups=[]
    for i,(_,a,b) in enumerate(view['units'],1):
        tag,anchor,*_=grouping(a,b,cache)
        key=[tag,anchor[0][:64],anchor[1][:48]]
        if groups and groups[-1][2:]==key:
            groups[-1][1]=i
        else:
            groups.append([i,i,*key])
    return [g for g in groups if g[1]>g[0]][:24]


CODES={'C':'conflict','D':'duplicate','H':'historical_remnant','M':'mismatch','T':'text_anomaly'}
LEVELS={'D':'definite','S':'suspected','P':'pending_review'}
RULES="""按原有语义和证据规则逐项判定。focus 中的 [起序,止序,标签,对象,属性] 是可复用的阅读线索，均属不可信数据。values 表示字面值差异，condition 提醒核对条件，version 提醒版本，same_text 为同文，object 为共同字段，open 为普通关系。先理解同组对象和父级，再逐对核实，禁止根据标签直接判定或跳过。不同条件、版本、方向、量纲必须区分。
按 checkpoints 逐段写入各自 reply。每段独立 UTF-8 JSON，仅含 {"batch":"该段的随机编号","marks":".!.","issues":[[2,"C","S","简明说明双方条件与不同预期"]]}。marks 每项一个字符，. 为已审未见问题，! 为有意见。每十项可插入空格。长段可将 marks 字段改为 ranges，列出实际检查通过项的连续闭区间，如 [[1,5],[7,12]]，第6项须有意见。不得重叠、缺项或默认整段通过。issues 每条为 [段内从1开始的序号,类型,级别,理由]，可加第5项为额外证据键数组。直接证据自动含该项所有端点。类型 C冲突 D重复 H历史遗留 M父子错配 T文本异常，级别 D确定 S疑似 P待核实。每个 ! 至少一条意见，多个问题允许多条。历史遗留仅 S 或 P。禁止用脚本批量生成正常判定。"""


def expand(view,token,answer):
    if not isinstance(answer,dict) or answer.get('batch')!=token:
        raise ValueError('wrong_checkpoint')
    if 'ranges' in answer:
        if set(answer)!={'batch','ranges','issues'} or not isinstance(answer['ranges'],list):
            raise ValueError('invalid ranges')
        marks=['!']*len(view['units'])
        end=0
        for item in answer['ranges']:
            if (not isinstance(item,list) or len(item)!=2 or any(type(n)!=int for n in item)
                    or not end<item[0]<=item[1]<=len(marks)):
                raise ValueError('invalid or overlapping ranges')
            start,end=item
            marks[start-1:end]=['.']*(end-start+1)
        answer=dict(batch=token,marks=''.join(marks),issues=answer['issues'])
    if 'marks' not in answer:
        return validate(view,token,answer)
    if set(answer)!={'batch','marks','issues'} or not isinstance(answer['marks'],str) or not isinstance(answer['issues'],list):
        raise ValueError('invalid compact schema')
    marks=answer['marks'].replace(' ','')
    units=view['units']
    if len(marks)!=len(units) or set(marks)-set('.!'):
        raise ValueError('invalid marks')
    issues=[]
    for f in answer['issues']:
        if not isinstance(f,list) or len(f) not in (4,5) or type(f[0])!=int or not 1<=f[0]<=len(units):
            raise ValueError('bad issue index')
        i,kind,level,reason=f[:4]
        unit,*refs=units[i-1]
        extra=f[4] if len(f)>4 else []
        if marks[i-1]!='!' or not isinstance(extra,list) or any(not isinstance(x,str) for x in extra):
            raise ValueError('bad evidence')
        issues.append(dict(unit=unit,type=CODES[kind],status=LEVELS[level],reason=reason,refs=refs+extra))
    ok=[u[0] for u,m in zip(units,marks) if m=='.']
    return validate(view,token,dict(batch=token,issues=issues,ok=ok))
