"""Offline, read-only diagnostic replay of completed native 0.7.0 / 0.7.1 / 0.7.2 / 0.8.0 / 0.8.1 / 0.8.2 / 0.8.3 / 0.8.4 RUN directories."""
from collections import Counter,defaultdict
from contextlib import closing
import argparse,math,json,re,sqlite3,sys
from pathlib import Path
from vfl_receipts import inspect_bytes,admit,MAX_BYTES
from vfl_focus import subset
from vfl_data import get,digest,js
from vfl_contract import ADVICE


def summary(values):
    a=sorted(values)
    return dict(count=len(a),**{k:a[math.ceil(len(a)*n)-1] if a else None
        for k,n in [('p50',.5),('p90',.9),('max',1)]})


def replay(run,details=False):
    root=Path(run).resolve()
    dbfile=root/'state.sqlite3'
    if dbfile.is_symlink() or not dbfile.is_file():
        raise ValueError('missing native RUN database')
    for suffix in ('-wal','-journal'):
        path=Path(str(dbfile)+suffix)
        if path.exists() and path.stat().st_size:
            raise ValueError('unmerged SQLite journal; use a consistent closed snapshot')
    with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=1')
        db.execute('PRAGMA trusted_schema=OFF')
        cfg=get(db,'batch_plan') or {}
        ver=cfg.get('version')
        if ver not in ('0.7.0','0.7.1','0.7.2','0.8.0','0.8.1','0.8.2','0.8.3','0.8.4') or not cfg.get('native'):
            raise ValueError('expected a 0.7.0, 0.7.1, 0.7.2, 0.8.0, 0.8.1 , 0.8.2, 0.8.3 or 0.8.4 native RUN')
        old=ver=='0.7.0'
        if db.execute("SELECT 1 FROM native_groups WHERE result='pending' LIMIT 1").fetchone():
            raise ValueError('in-flight groups; use a closed RUN after checking returned groups')
        codes=Counter()
        legacy_codes=Counter()
        old_errors=Counter()
        summary_rows=[]
        flags=Counter()
        tags=Counter()
        primary=Counter()
        text_issues=0
        completion=[]
        first=set()
        passed={}
        failed=[]
        seen=Counter()
        recovery=Counter()
        phases=defaultdict(Counter)
        counters=Counter()
        for row in db.execute("SELECT id,kind,payload,answer FROM batches WHERE state='done'"):
            payload=json.loads(row['payload'])
            targets={u[0]:u[1] for u in payload['units']}
            for f in json.loads(row['answer'])['issues']:
                if f['type']=='text_anomaly':
                    text_issues+=1
                    primary[targets[f['unit']]]+=1
                    tags[tuple(sorted(f['refs']))]+=1
        for g in db.execute("SELECT issued_ns,(SELECT max(w.received_ns) FROM work w JOIN native_tickets t USING(token) WHERE t.group_id=g.group_id) AS last FROM native_groups g"):
            if g['last'] and g['last']>=g['issued_ns']:
                completion.append(round((g['last']-g['issued_ns'])/1e9,2))
        for w in db.execute("""SELECT w.*,t.group_id,b.payload FROM work w JOIN native_tickets t USING(token)
                                JOIN batches b ON w.batch=b.id ORDER BY w.id"""):
            if not re.fullmatch('g?[a-f0-9]{10,32}',w['group_id']):
                raise ValueError('invalid group identifier')
            view=json.loads(w['payload'])
            if digest([cfg['policy'],view])[:20]!=w['batch']:
                raise ValueError('logical batch integrity mismatch')
            if w['phase']=='audit':
                view['units'].reverse()
            if w['ids']:
                ix={u[0]:u for u in view['units']}
                ids=json.loads(w['ids'])
                scope=ids
                if ver in ('0.8.0','0.8.1','0.8.2','0.8.3','0.8.4') and w['root']:
                    orig=db.execute('SELECT ids FROM work JOIN pieces USING(token) WHERE part=?',(w['root'],)).fetchone()
                    if orig and orig[0]:
                        scope=json.loads(orig[0])
                view=dict(subset(view,[ix[k] for k in scope]),units=[ix[k] for k in ids])
            for p in db.execute('SELECT * FROM pieces WHERE token=? ORDER BY lo',(w['token'],)):
                key=p['part']
                if not re.fullmatch('[a-f0-9]{20}',key):
                    raise ValueError('invalid checkpoint identifier')
                units=view['units'][p['lo']:p['hi']]
                n=len(units)
                if not n or n!=p['hi']-p['lo']:
                    raise ValueError('invalid persisted range')
                ids=[(w['phase'],u[0]) for u in units]
                repeated=sum(k in first for k in ids)
                counters['repeated_unit_attempts']+=repeated
                first.update(ids)
                seen.update(ids)
                counters['attempted_units']+=n
                counters['segments']+=1
                phase=phases[w['phase']]
                phase['attempts']+=1
                err=p['error']
                if not err:
                    passed.update(dict.fromkeys(ids,w['id']))
                    phase['historical_pass']+=1
                    continue
                held=set()
                if not old and p['answer']:
                    accepted=json.loads(p['answer'])
                    held={*accepted['ok'],*(f['unit'] for f in accepted['issues'])}
                    passed.update({k:w['id'] for k in ids if k[1] in held})
                failed.append((w['id'],[k for k in ids if k[1] not in held]))
                phase['historical_failed']+=1
                old_errors[err if err in ('invalid','missing','overflow','rate_limit') else 'other']+=1
                if not old and p['details'] and any(e['code']=='RATE_LIMIT' for e in json.loads(p['details'])):
                    data=None
                    errors=[dict(code='RATE_LIMIT')]
                elif err in ('missing','overflow'):
                    # A late reply cannot establish what existed at collection time.
                    data=None
                    errors=[dict(code=err.upper())]
                elif not old:
                    data=p['raw']
                    errors=[dict(code='RAW_UNAVAILABLE')]
                else:
                    path=root/'native'/w['group_id']/(key+'.reply.json')
                    if any(x.is_symlink() for x in (path,path.parent,path.parent.parent)):
                        raise ValueError('unsafe historical reply path')
                    data=path.read_bytes() if path.is_file() and path.stat().st_size<=MAX_BYTES else None
                    errors=[dict(code='RAW_UNAVAILABLE')]
                saved=0
                if data is not None:
                    full=dict(view,units=units)
                    ans,errors,fixed=admit(full,key,data)
                    if ver in ('0.8.0','0.8.1','0.8.2','0.8.3','0.8.4'):
                        first_raw=db.execute('SELECT raw FROM worker_drafts WHERE part=?',(key,)).fetchone()
                        if first_raw:
                            from vfl_receipts import merge_checked
                            ans,errors,fixed=merge_checked(full,key,data,first_raw[0])
                    else:
                        _,old_codes,_=inspect_bytes(subset(view,units),key,data)
                        legacy_codes.update(x['code'] for x in old_codes)
                        d=sum(e['code']=='BAD_REFS' for e in old_codes)-sum(e['code']=='BAD_REFS' for e in errors)
                        recovery['refs_resolved_by_packet_scope']+=max(0,d)
                    saved=len(ans['ok'])+len({f['unit'] for f in ans['issues']}) if ans else 0
                    recovery['normalized_fields']+=fixed
                    recovery['replayed_segments']+=1
                    if not errors:
                        recovery['fully_valid_under_080']+=1
                    elif saved:
                        recovery['partially_valid_under_080']+=1
                recovery['valid_units_in_failed_attempts']+=saved
                recovery['remaining_unit_attempts']+=n-saved
                for e in errors:
                    codes[e['code']]+=1
                flags.update(set(e['code'] for e in errors))
                if details:
                    summary_rows.append(dict(group=w['group_id'],part=key,phase=w['phase'],size=n,
                                             valid=saved,errors=errors))
        for i,(serial,keys) in enumerate(failed):
            later=sum(passed.get(k,-1)>serial for k in keys)
            recovery['historically_reaccepted_attempts']+=later
            recovery['without_later_acceptance_attempts']+=len(keys)-later
            if details:
                summary_rows[i].update(historically_rejected=len(keys),later_accepted=later)
        return dict(tool='vfl_diagnose/0.8.4',version=ver,read_only=True,model_called=False,
                    source='residual_files' if old else 'saved_raw',historical_failures=dict(old_errors),
                    error_segments=dict(flags),errors=dict(codes),prior_scope_errors=dict(legacy_codes),recovery=dict(recovery),
                    phases={k:dict(v) for k,v in phases.items()},totals=dict(counters),unique_phase_units=len(first),
                    max_attempts_per_unit=max(seen.values(),default=0),group_return_s=summary(completion),
                    sample_methods=dict(db.execute('SELECT method,count(*) FROM audit_selection GROUP BY method')),
                    text_anomaly=dict(raw_issues=text_issues,distinct_primary_keys=len(primary),distinct_evidence_sets=len(tags),
                                      repeated_evidence_sets=sum(n>1 for n in tags.values())),
                    guidance={k:ADVICE.get(k,'历史回执缺失或过大，无法回放') for k in codes},
                    **({'failed_segments':summary_rows} if details else {}))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',required=True,type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--details',action='store_true',help='include only short group, part and unit IDs, no original text')
    args=p.parse_args()
    try:
        result=replay(args.run,args.details)
        if args.out:
            target=args.out.resolve()
            if target.is_relative_to(args.run.resolve()):
                raise ValueError('output must be outside RUN')
            with target.open('x',encoding='utf-8') as f:
                json.dump(result,f,indent=2,ensure_ascii=False)
            print(js(dict(ok=True,errors=result['errors'],recovery=result['recovery'])))
        else:
            print(js(result))
        return 0
    except FileExistsError:
        print(js(dict(ok=False,error='输出文件已存在，请换用新文件名')))
        return 2
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,IndexError,RecursionError) as exc:
        print(js(dict(ok=False,error=str(exc)[:160] if type(exc)==ValueError else type(exc).__name__)))
        return 2


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
