"""Lossless wire encoding and business-object comparison tables for native workers."""
from collections import defaultdict,Counter
from itertools import groupby
import re
from vfl_recall import features, ID
from vfl_data import js


# Recognise explicit owners in notes like "ez 的 value=1". Bare field names alone
# do not identify an object. This enrichment never participates in retrieval.
OWNER=re.compile(r'(?<![A-Za-z0-9_.])('+ID+r')\s*的\s*('+ID+r')(?=\s*(?:[=<>:!]|为|是|等于))',re.I)
GENERIC={'value','bins','bin','data','status','mode','result','count','width','latency','response_code','error_code','reset_value'}

def evidence(row,names):
    text=row['text']
    enriched=OWNER.sub(lambda m:m[1]+'.'+m[2],text)
    conditions,known,facts,legacy=features(dict(row,text=enriched),names)
    return conditions,known,[t for t in facts if t[0] not in GENERIC],legacy


def index(rows,names):
    return {r[0]:evidence({'text':r[4]}, names) for r in rows}


def axes(facts):
    return {f[:2] for f in facts[2]}


def anchor(unit,info):
    _,a,b=unit
    common=axes(info[a]) & axes(info[b])
    if not common:
        return None
    def values(key,axis):
        return {f[2] for f in info[key][2] if f[:2]==axis}
    # Keep the full source and every other dimension visible regardless of the reading order.
    return min(common,key=lambda axis:(values(a,axis)==values(b,axis),axis))


def arrange(view):
    """Order only the execution copy. Unstructured comparisons keep a shared endpoint together."""
    if view['kind']!='pair':
        return view['units']
    info=index(view['records'],view.get('names',{}))
    def order(u):
        key=anchor(u,info)
        return (key is None,key or ('',''),u[1],u[2])
    return sorted(view['units'],key=order)


def pivots(view,board):
    # Repeated left endpoints are reading aids, never evidence of an object match.
    if view['kind']!='pair':
        return []
    mapped={i for a,b,*rest in board for i in range(a,b+1)}
    result=[]
    for key,items in groupby(enumerate(view['units'],1),lambda r:r[1][1] if r[0] not in mapped else None):
        if key:
            ids=[i for i,u in items]
            if len(ids)>=4:
                result.append([ids[0],ids[-1],key])
    return result


def matrix(view):
    if view['kind']!='pair':
        return []
    info=index(view['records'],view.get('names',{}))
    groups=[]
    for key,items in groupby(enumerate(view['units'],1),lambda item:anchor(item[1],info)):
        if not key:
            continue
        rows=list(items)
        if len(rows)<2:
            continue
        keys=dict.fromkeys(k for _,unit in rows for k in unit[1:])
        cases=[]
        for k in keys:
            conditions,known,facts,legacy=info[k]
            cases.append([k,[f[2] for f in facts if f[:2]==key],list(conditions),known,legacy])
        groups.append([rows[0][0],rows[-1][0],*key,cases])
    return groups


def pack(rows):
    """Intern exact repeated strings and same-row coordinate layouts. Never trim original text."""
    text_counts=Counter(r[4] for r in rows)
    texts={s:i for i,s in enumerate(s for s,n in text_counts.items() if n>1 and len(s.encode())>=40)}
    templates={}
    result=[]
    for original in rows:
        row=list(original)
        if row[4] in texts:
            row[4]={'t':texts[row[4]]}
        if len(row)==7 and isinstance(row[5],list) and len(row[5])>1:
            refs=[re.fullmatch(r'([A-Z]+)([1-9][0-9]*)',x) for x in row[5][1:]]
            if all(refs) and len({m[2] for m in refs})==1:
                layout=(row[5][0],tuple(m[1] for m in refs),row[6])
                row[5:]=[templates.setdefault(layout,len(templates)),int(refs[0][2])]
        result.append(row)
    tables={'layouts':[[s,list(cols),status] for s,cols,status in templates],'texts':list(texts)}
    if len(js(dict(tables,records=result)).encode())>=len(js(dict(records=rows)).encode()):
        return {},rows
    if unpack(dict(tables,records=result))!=rows:
        raise ValueError('wire encoding changed evidence')
    return tables,result


def unpack(doc):
    result=[]
    for raw in doc['records']:
        row=list(raw)
        if isinstance(row[4],dict):
            row[4]=doc['texts'][row[4]['t']]
        if len(row)==7 and type(row[5])==int:
            sheet,cols,status=doc['layouts'][row[5]]
            row[5:]=[[sheet,*[col+str(row[6]) for col in cols]],status]
        result.append(row)
    return result


def portfolio(records,pairs,reviewed,flagged,names):
    """Independent pair ledger. Multi-attribute pairs may occur on several axes."""
    info={k:evidence(records[k],names) for k in {r for endpoints in pairs.values() for r in endpoints}}
    groups=defaultdict(list)
    unmatched=[]
    for uid,(a,b) in pairs.items():
        shared=axes(info[a]) & axes(info[b])
        if not shared:
            unmatched.append(uid)
        for key in sorted(shared):
            groups[key].append(uid)
    grouped=set(pairs)-set(unmatched)
    result=[]
    for (obj,attr),ids in sorted(groups.items()):
        members=list(dict.fromkeys(k for uid in ids for k in pairs[uid]))
        result.append(dict(object=obj,attribute=attr,records=[records[k]['record_key'] for k in members],
            units=ids,reviewed=sum(u in reviewed for u in ids),flagged=sum(u in flagged for u in ids)))
    stats=dict(total_pairs=len(pairs),reviewed_pairs=len(reviewed),grouped_pairs=len(grouped),
               grouped_reviewed=len(grouped & reviewed),fallback_pairs=len(unmatched),
               fallback_reviewed=len(set(unmatched)&reviewed),axes=len(groups),
               multi_pair_axes=sum(len(ids)>1 for ids in groups.values()))
    return dict(summary=stats,groups=result,fallback=unmatched)


def compact_matrix(view,record_bytes):
    """Share derived variants, never decisions. Bound only the optional hints."""
    board=matrix(view)
    for group in board:
        bins={}
        for key,*case in group[4]:
            bins.setdefault(js(case),[[],*case])[0].append(key)
        group[4]=list(bins.values())
    budget=min(8192,max(1200,record_bytes//3))
    # Prefer the tables with the most comparisons per byte. An expensive table
    # must not displace every other group in the request.
    size=len(js(board).encode())
    if size>budget:
        for g in sorted(board,key=lambda g:len(js(g[4]).encode())/(g[1]-g[0]+1),reverse=True):
            size-=len(js(g[4]).encode())-2
            g[4]=[]
            if size<=budget:
                break
    return board if size<=8192 else []
