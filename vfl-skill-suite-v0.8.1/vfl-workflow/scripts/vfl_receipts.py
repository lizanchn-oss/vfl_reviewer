"""Strict, unit-level receipt admission and worker checks and explicit range receipts."""
from collections import defaultdict
from pathlib import Path
import argparse,json,re,sys,time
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
        # Only remove trailing commas outside strings. Duplicate keys still fail.
        try:
            return strict_loads(text),bool(wrapped)
        except json.JSONDecodeError:
            fixed=re.sub(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])',lambda m:'' if m[0]==',' else m[0],text)
            if fixed==text:
                raise
            return strict_loads(fixed),True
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


def explicit_done(answer,units):
    n=len(units)
    done=set()
    last=0
    if not isinstance(answer['done'],list):
        raise Bad('BAD_DONE')
    spans=answer['done']
    if len(spans)==2 and all(type(i)==int for i in spans):
        spans=[spans]
    for r in spans:
        if (not isinstance(r,list) or len(r)!=2 or any(type(i)!=int for i in r)
                or not last<r[0]<=r[1]<=n):
            raise Bad('BAD_DONE')
        last=r[1]
        done.update(range(r[0],last+1))
    per=defaultdict(list)
    fixed=int(spans is not answer['done'])
    for item in answer['issues']:
        if not isinstance(item,list) or not item:
            raise Bad('BAD_INDEX')
        grouped=isinstance(item[0],list)
        ids=item[0] if grouped else [item[0]]
        if not ids or len(ids)>n or any(type(i)!=int or not 1<=i<=n for i in ids):
            raise Bad('BAD_INDEX')
        for i in ids:
            if i not in done:
                per[i].append('OUTSIDE_DONE')
                continue
            if grouped:
                per[i].append('INDIVIDUAL')
                continue
            if len(item) not in (4,5) or (len(item)==5 and not isinstance(item[4],list)):
                per[i].append('BAD_ISSUE')
                continue
            uid,*keys=units[i-1]
            extra=item[4] if len(item)==5 else []
            if not all(isinstance(k,str) for k in extra):
                per[i].append('BAD_REFS')
                continue
            refs=list(dict.fromkeys(keys+extra))
            fixed+=int(len(refs)!=len(keys)+len(extra))
            typ,status=item[1:3]
            per[i].append(dict(unit=uid,type=TYPES.get(typ,typ) if isinstance(typ,str) else None,
                    status=LEVELS.get(status,status) if isinstance(status,str) else None,reason=item[3],refs=refs))
    for i in range(1,n+1):
        if i not in done and i not in per:
            per[i].append('NOT_DONE')
    return done-set(per),per,fixed


def positions(answer,units):
    """Reject unlocatable errors. An invalid position must never shift the other verdicts."""
    n=len(units)
    idx={u[0]:i for i,u in enumerate(units,1)}
    issues=answer.get('issues')
    if not isinstance(issues,list):
        raise Bad('BAD_SCHEMA')
    if set(answer)=={'batch','done','issues'}:
        return explicit_done(answer,units)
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
                    if isinstance(issue,str):
                        problem=issue
                    elif set(issue)!={'unit','type','status','refs','reason'}:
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


def admit(view,key,data):
    """Read legacy output without trusting malformed grouped verdicts."""
    ans,errors,fixed=inspect_bytes(view,key,data)
    if not errors or errors[0]['code']!='BAD_TEXT_GROUP':
        return ans,errors,fixed
    # A legacy group may be illegal even with reliable positions. Salvage only
    # independently marked neighbours, never infer that a grouped issue passed.
    doc,_=decode(data)
    rebuilt=[]
    for item in doc['issues']:
        if isinstance(item,list) and item and isinstance(item[0],list):
            ids=item[0]
            if not ids or len(ids)>len(view['units']) or any(type(i)!=int or not 1<=i<=len(view['units']) for i in ids):
                return ans,errors,fixed
            rebuilt.extend([[i] for i in ids])
        else:
            rebuilt.append(item)
    doc['issues']=rebuilt
    return inspect_bytes(view,key,js(doc).encode())


def segment(view,units):
    # All extra references visible to the worker are valid throughout this request.
    return dict(view,units=units)


def read_doc(request):
    from vfl_objects import unpack
    if request.is_symlink() or not request.name.endswith('.request.json'):
        raise ValueError('invalid request')
    doc=strict_loads(request.read_text(encoding='utf-8'))
    if not re.fullmatch('[0-9a-f]{20}',doc['batch']) or request.name!=doc['batch']+'.request.json':
        raise ValueError('identity mismatch')
    doc['records']=unpack(doc)
    if 'evidence_file' in doc:
        from vfl_data import digest
        path=request.with_name(doc['batch']+'.evidence.jsonl')
        if path.is_symlink() or path.name!=doc['evidence_file']:
            raise ValueError('invalid evidence file')
        extra=[strict_loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
        if digest(extra)!=doc['evidence_digest']:
            raise ValueError('evidence modified')
        doc['records'].extend(extra)
    return doc


def check_file(request,part,doc=None,save=False):
    if not re.fullmatch('[0-9a-f]{20}',part):
        raise ValueError('invalid part')
    doc=doc or read_doc(request)
    c=next(c for c in doc['checkpoints'] if c['batch']==part)
    view=segment(doc,doc['units'][c['first']-1:c['last']])
    path=request.with_name(part+'.reply.json')
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_BYTES:
        return dict(valid=False,errors=[dict(code='MISSING',hint=ADVICE['MISSING'])])
    raw=path.read_bytes()
    _,errors,fixed=admit(view,part,raw)
    if save:
        snapshot=request.with_name(part+'.first')
        if not snapshot.exists():
            with snapshot.open('xb') as f:
                f.write(raw)
    return dict(valid=not errors,normalized=fixed,errors=[dict(e,hint=ADVICE[e['code']]) for e in errors])


def check_request(request):
    start=time.monotonic()
    doc=read_doc(request)
    failed={}
    for c in doc['checkpoints']:
        res=check_file(request,c['batch'],doc,True)
        if not res['valid']:
            failed[c['batch']]=res['errors']
    data=dict(valid=not failed,parts=len(doc['checkpoints']),failed=len(failed),
              elapsed_ms=round((time.monotonic()-start)*1000))
    log=request.with_name(doc['batch']+'.check.json')
    if not log.exists():
        with log.open('x',encoding='utf-8') as f:
            f.write(js(data))
    return dict(data,errors=failed)


def merge_checked(view,key,data,first):
    # A local rewrite cannot overwrite already verified units.
    saved,before,_=admit(view,key,first)
    new,errors,fixed=admit(view,key,data)
    if not before:
        return saved,[],0
    if not saved:
        return new,errors,fixed
    locked=set(saved['ok'])|{x['unit'] for x in saved['issues']}
    if new:
        saved['ok'].extend(k for k in new['ok'] if k not in locked)
        saved['issues'].extend(x for x in new['issues'] if x['unit'] not in locked)
    else:
        return saved,before,0
    return saved,[e for e in errors if e.get('unit') not in locked],fixed


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--request',required=True,type=Path)
    p.add_argument('--part')
    p.add_argument('--probe',action='store_true')
    args=p.parse_args()
    try:
        if args.probe:
            doc=read_doc(args.request)
            if args.request.parent.name.endswith('.native-probe') and doc.get('probe') is True:
                marker=args.request.with_name(doc['batch']+'.capable')
                if not marker.exists():
                    with marker.open('x',encoding='ascii') as f:
                        f.write(doc['batch'])
                r=dict(valid=True)
            else:
                raise ValueError('invalid probe')
        else:
            r=check_file(args.request,args.part) if args.part else check_request(args.request)
    except (OSError,ValueError,StopIteration,TypeError,KeyError,IndexError,RecursionError):
        r=dict(valid=False,error='check_request_and_reply_paths')
    print(js(r))
    sys.exit(0 if r['valid'] else 2)
