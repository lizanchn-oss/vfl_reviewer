"""Strict, unit-level receipt admission and a read-only worker self-check."""
from collections import defaultdict
from pathlib import Path
import argparse,json,re,sys
from vfl_data import js
from vfl_packets import strict_loads,validate
from vfl_focus import subset
from vfl_contract import TYPES,LEVELS,LIMIT,ADVICE,evidence_error

MAX_BYTES=8*1024*1024


class Bad(ValueError):
    pass


def decode(data):
    if len(data)>MAX_BYTES:
        raise Bad('OVERFLOW')
    text=data.decode('utf-8-sig').strip()
    wrapped=re.fullmatch(r'\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}',text,re.S|re.I)
    if wrapped:
        text=wrapped[1]
    try:
        return strict_loads(text),bool(wrapped)
    except json.JSONDecodeError as e:
        raise Bad('TRUNCATED' if not text.endswith('}') or 'Unterminated' in e.msg else 'BAD_JSON')
    except ValueError as e:
        raise Bad('AMBIGUOUS' if 'duplicate' in str(e) else 'BAD_JSON')


def explicit_issues(issues,units):
    # Only T may share wording. No implicit ranges, no extra references, no shared ok.
    for item in issues:
        if isinstance(item,list) and item and isinstance(item[0],list):
            ids=item[0]
            if (len(item)!=4 or item[1]!='T' or not 2<=len(ids)<=len(units)
                    or any(type(i)!=int or not 1<=i<=len(units) for i in ids)
                    or len(set(ids))!=len(ids)):
                raise Bad('BAD_TEXT_GROUP')
            if len(units[0])==3 and not set.intersection(*(set(units[i-1][1:]) for i in ids)):
                raise Bad('BAD_TEXT_GROUP')
            for i in ids:
                yield [i,*item[1:]]
        else:
            yield item


def positions(answer,units):
    """Reject unlocatable errors. An invalid position must never shift the other verdicts."""
    n=len(units)
    idx={u[0]:i for i,u in enumerate(units,1)}
    issues=answer.get('issues')
    if not isinstance(issues,list):
        raise Bad('BAD_SCHEMA')
    per=defaultdict(list)
    fixed=0
    if set(answer)=={'batch','ok','issues'}:
        names=answer['ok']
        if not isinstance(names,list) or not all(isinstance(k,str) and k in idx for k in names):
            raise Bad('BAD_INDEX')
        ok={idx[k] for k in names}
        if len(ok)!=len(names):
            raise Bad('AMBIGUOUS')
        for f in issues:
            if not isinstance(f,dict) or not isinstance(f.get('unit'),str) or f['unit'] not in idx:
                raise Bad('BAD_INDEX')
            per[idx[f['unit']]].append(f)
        if ok & per.keys():
            raise Bad('AMBIGUOUS')
        return ok,per,fixed
    if set(answer)=={'batch','marks','issues'}:
        marks=answer['marks']
        if not isinstance(marks,str):
            raise Bad('BAD_MARKS')
        clean=re.sub(r'[ \n\r\t]','',marks)
        if len(clean)!=n or set(clean)-set('.!'):
            raise Bad('BAD_MARKS')
        ok={i for i,m in enumerate(clean,1) if m=='.'}
    elif set(answer)=={'batch','ranges','issues'} and isinstance(answer['ranges'],list):
        ok=set()
        last=0
        for span in answer['ranges']:
            if (not isinstance(span,list) or len(span)!=2 or any(type(x)!=int for x in span)
                    or not last<span[0]<=span[1]<=n):
                raise Bad('BAD_RANGES')
            last=span[1]
            ok.update(range(span[0],last+1))
    else:
        raise Bad('BAD_SCHEMA')
    for f in explicit_issues(issues,units):
        if not isinstance(f,list) or not f or type(f[0])!=int or not 1<=f[0]<=n:
            raise Bad('BAD_INDEX')
        i=f[0]
        if i in ok:
            raise Bad('AMBIGUOUS')
        if len(f) not in (4,5) or (len(f)==5 and not isinstance(f[4],list)):
            per[i].append({})
            continue
        unit,*targets=units[i-1]
        extra=f[4] if len(f)==5 else []
        if not all(isinstance(k,str) for k in extra):
            per[i].append({})
            continue
        refs=list(dict.fromkeys(targets+extra))
        fixed+=int(len(refs)!=len(targets+extra))
        typ=TYPES.get(f[1],f[1]) if isinstance(f[1],str) else None
        status=LEVELS.get(f[2],f[2]) if isinstance(f[2],str) else None
        per[i].append(dict(unit=unit,type=typ,status=status,reason=f[3],refs=refs))
    return ok,per,fixed


def inspect_bytes(view,key,data):
    units=view['units']
    try:
        answer,wrapped=decode(data)
        if not isinstance(answer,dict) or answer.get('batch')!=key:
            raise Bad('WRONG_BATCH')
        ok,per,fixed=positions(answer,units)
        rows={r[0]:r for r in view['records']}
        result=dict(batch=key,ok=[],issues=[])
        kept=[]
        errors=[]
        for i,(u,*targets) in enumerate(units,1):
            if i in ok:
                result['ok'].append(u)
            else:
                problem='MISSING_ISSUE' if i not in per else None
                for issue in per[i]:
                    if set(issue)!={'unit','type','status','refs','reason'}:
                        problem='BAD_ISSUE'
                    else:
                        problem=evidence_error(issue['type'],issue['status'],issue['refs'],rows,set(targets))
                        reason=issue['reason']
                        if not problem and (not isinstance(reason,str) or not reason.strip() or len(reason)>LIMIT):
                            problem='BAD_REASON'
                    if problem:
                        break
                if problem:
                    errors.append(dict(index=i,unit=u,code=problem))
                    continue
                result['issues'].extend(per[i])
            kept.append(units[i-1])
        if kept:
            validate(dict(view,units=kept),key,result)
            js(result).encode('utf-8')
        return result if kept else None,errors,fixed+int(wrapped)
    except Bad as e:
        code=str(e)
    except (ValueError,TypeError,IndexError,KeyError,OverflowError,RecursionError,AttributeError):
        code='BAD_SCHEMA'
    return None,[dict(code=code)],0


def check_file(request,part):
    if request.is_symlink() or not request.name.endswith('.request.json') or not re.fullmatch('[0-9a-f]{20}',part):
        raise ValueError('invalid request path or part')
    doc=strict_loads(request.read_text(encoding='utf-8'))
    from vfl_objects import unpack
    doc['records']=unpack(doc)
    c=next(c for c in doc['checkpoints'] if c['batch']==part)
    view=subset(doc,doc['units'][c['first']-1:c['last']])
    path=request.with_name(part+'.reply.json')
    if path.is_symlink() or path.stat().st_size>MAX_BYTES:
        raise ValueError('invalid reply')
    _,errors,fixed=inspect_bytes(view,part,path.read_bytes())
    return dict(valid=not errors,normalized=fixed,errors=[dict(e,hint=ADVICE[e['code']]) for e in errors])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--request',required=True,type=Path)
    p.add_argument('--part',required=True)
    args=p.parse_args()
    try:
        r=check_file(args.request,args.part)
    except (OSError,ValueError,StopIteration,TypeError,KeyError,IndexError):
        r=dict(valid=False,error='check_request_and_reply_paths')
    print(js(r))
    sys.exit(0 if r['valid'] else 2)
