"""Native host scheduling and evidence of overlapping file activity. Never launches a CLI."""
from collections import Counter
from pathlib import Path

from vfl_packets import settings
from vfl_recall import allocate


def adaptive_plan(records,local,edges,p,recall,rows,options):
    """Consider a wider plan only if every older relationship is retained."""
    baseline,extra=allocate(records,local,edges,p,recall)
    options['rows']=rows
    options['original_batches']=len(baseline)
    options['parallel']=options.get('parallel') or (20)
    auto=options.get('auto_profile',False)
    options['sizing']='standard' if auto else 'explicit'
    if auto and rows<=1000:
        small=rows<=350
        # 16K is still the per-file output target. The estimate assumes sparse
        # findings; a dense/long response can be split without dropping evidence.
        trial=settings(dict(p,local_items=360 if small else 200,pair_items=400 if small else 300,
                            input_bytes=98304 if small else 81920,output_per_item=40 if small else 52))
        candidate=dict(stats=recall['stats'].copy(),proposals=[r.copy() for r in recall['proposals']])
        jobs,more=allocate(records,local,edges,trial,candidate)
        if (len(jobs)<len(baseline) and {tuple(x[1:]) for x in extra}<={tuple(x[1:]) for x in more}):
            options['sizing']='small' if small else 'medium'
            recall.update(candidate)
            p,baseline,extra=trial,jobs,more
    options['planned_batches']=len(baseline)
    from vfl_focus import regroup
    return p,regroup(records,baseline,p,options),extra


def distribute(items,options,profile,audit=False,remaining=None):
    """Use all available slots, balancing estimated cost. Each pair stays atomic."""
    width=options['parallel']
    per=1 if audit else options['packets']
    mix=options['sizing'] in ('small','medium')
    limit=profile['context_tokens']-profile['reserved_tokens']
    # Look one packet ahead and avoid leaving an avoidable singleton tail.
    if not audit and width>1 and per>1 and remaining==width*per+1:
        items=items[:-2]
    # The input is a bounded window of pending packets, in queue order.
    # Expensive packets first when mixing is allowed, so short ones fill holes.
    order=sorted(items,key=lambda i:-i[2]) if mix else items
    groups=[]
    assigned={}
    for ident,kind,cost in order:
        choices=[i for i,g in enumerate(groups) if len(g['jobs'])<per and
                 (mix or g['kind']==kind) and g['cost']+cost<=limit]
        if len(groups)<width:
            pos=len(groups)
            groups.append(dict(kind=kind,cost=0,jobs=[]))
        elif choices:
            pos=min(choices,key=lambda i:(groups[i]['cost'],i))
        else:
            continue
        g=groups[pos]
        g['cost']+=cost
        g['jobs'].append(ident)
        assigned[ident]=pos
    if not audit and width>1 and remaining==len(assigned)+1:
        for g in reversed(groups):
            if len(g['jobs'])>1:
                del assigned[g['jobs'][-1]]
                break
    return assigned


def record_timing(db,run,group,first_try):
    """Use the host filesystem's clock only. Missing or replayed intervals are unknown."""
    row=db.execute('SELECT * FROM native_groups WHERE group_id=?',(group,)).fetchone()
    if row['result']!='pending':
        return
    entries=list(db.execute('SELECT token,state FROM native_tickets WHERE group_id=?',(group,)))
    if first_try:
        return
    start=end=None
    state='unknown'
    if all(x['state']=='done' for x in entries):
        root=Path(run)/'native'/group
        marker=root/'started.txt'
        try:
            stamps=[(root/(x['token']+'.reply.json')).stat().st_mtime_ns for x in entries]
            if marker.is_file() and not marker.is_symlink() and marker.stat().st_size<=128:
                t=marker.stat().st_mtime_ns
                if marker.read_text(encoding='utf-8-sig').strip()=='START' and row['issued_ns']<=t<min(stamps):
                    start,end,state=t,max(stamps),'observed'
        except (OSError,UnicodeError):
            pass
    with db:
        db.execute('UPDATE native_groups SET start_ns=?,end_ns=?,result=? WHERE group_id=?',
                   (start,end,state,group))


def waves(db):
    data={}
    for row in db.execute('SELECT * FROM native_groups ORDER BY rowid'):
        wave=data.setdefault(row['wave'],dict(wave=row['wave'],phase=row['phase'],groups=[]))
        wave['groups'].append(dict(group_id=row['group_id'],start_ns=row['start_ns'],
                                  end_ns=row['end_ns'],result=row['result']))
    for w in data.values():
        groups=w['groups']
        w['width']=len(groups)
        states={g['result'] for g in groups}
        if w['width']==1:
            w['timing']='single'
        elif 'pending' in states:
            w['timing']='pending'
        elif 'unknown' in states:
            w['timing']='unknown'
        else:
            peak=max(sum(x['start_ns']<=g['start_ns']<x['end_ns'] for x in groups) for g in groups)
            w['peak_overlap']=peak
            w['timing']='overlap' if peak==w['width'] else 'partial' if peak>1 else 'no_overlap'
        yield w


def summary(db):
    counts=Counter()
    review=audit=0
    for w in waves(db):
        counts[w['timing']]+=1
        if w['phase']=='review':
            review+=1
        else:
            audit+=1
    return dict(review_waves=review,audit_waves=audit,parallel_waves=review+audit-counts['single'],
                timing={k:counts[k] for k in ('overlap','partial','no_overlap','unknown','pending','single')})
