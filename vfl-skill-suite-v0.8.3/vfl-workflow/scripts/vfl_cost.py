"""Phase-separated telemetry from observed events. No estimated tokens."""
import math,json
from collections import defaultdict


def analysis(db):
    q=db.execute
    buckets={}
    for row in q("""WITH groups AS (
            SELECT group_id,w.phase AS phase,CASE WHEN min(w.attempt)>0 THEN 'retry'
                WHEN max(w.attempt)>0 THEN 'mixed' ELSE 'initial' END AS bucket
            FROM work w JOIN native_tickets t USING(token) GROUP BY group_id)
            SELECT phase,bucket,count(*),sum(prompt_tokens),sum(completion_tokens),sum(reasoning_tokens),
                   sum(requests),count(prompt_tokens),count(completion_tokens),count(reasoning_tokens),count(requests)
            FROM groups LEFT JOIN metrics USING(group_id) LEFT JOIN usage_extra USING(group_id)
            GROUP BY phase,bucket"""):
        buckets[row[0]+'_'+row[1]]=dict(zip(('groups','prompt_tokens','completion_tokens','reasoning_tokens',
            'requests','prompt_groups','completion_groups','reasoning_groups','request_groups'),row[2:]))
    check=q('SELECT count(*),sum(parts),sum(failed),sum(elapsed_ms) FROM worker_checks').fetchone()
    phases={}
    for phase in ('review','audit'):
        first=q("""SELECT count(*),coalesce(sum(error IS NULL),0),coalesce(sum(hi-lo),0),coalesce(sum(accepted),0)
                   FROM pieces JOIN work USING(token) WHERE phase=? AND attempt=0 AND details IS NOT NULL""",(phase,)).fetchone()
        total=q("SELECT coalesce(sum(units),0) FROM batches WHERE state!='split'" if phase=='review' else
                'SELECT coalesce(sum(units),0) FROM batches JOIN acp_samples ON id=batch').fetchone()[0]
        goal=dict(total_units=total,first_segments=first[0],first_pass_segments=first[1],
                  first_attempt_units=first[2],first_valid_units=first[3])
        checked,failed=q("""SELECT coalesce(sum(parts),0),coalesce(sum(failed),0)
                FROM worker_checks JOIN work USING(token) WHERE phase=? AND attempt=0""",(phase,)).fetchone()
        goal.update(first_self_checked_segments=checked,first_self_pass_segments=checked-failed if checked else None)
        phases[phase]=goal
        events=list(q("""SELECT issued_ns,received_ns,sum(accepted) FROM work w JOIN native_tickets USING(token)
                        JOIN native_groups g USING(group_id) JOIN pieces USING(token)
                        WHERE w.phase=? AND received_ns IS NOT NULL GROUP BY w.id ORDER BY received_ns""",(phase,)))
        goal['tail_10_s']=goal['tail_1_s']=None
        if total and sum(e[2] for e in events)==total:
            end=events[-1][1]
            n=0
            for _,received,count in events:
                n+=count
                for pct in (10,1):
                    key=f'tail_{pct}_s'
                    if n*100>=total*(100-pct) and goal[key] is None:
                        goal[key]=round((end-received)/1e9,3)
    chains={}
    spans=[]
    for root,start,received,parent,reason,part in q("""SELECT w.root,g.issued_ns,w.received_ns,w.parent,w.reason,p.part
                   FROM work w JOIN native_tickets t USING(token) JOIN native_groups g USING(group_id)
                   JOIN pieces p USING(token) WHERE w.received_ns IS NOT NULL ORDER BY w.id"""):
        base,depth,first=chains.get(parent,(received,0,None))
        chains[part]=(base,depth+int(bool(parent)),first or reason)
        if parent:
            spans.append(dict(generations=depth+1,elapsed_s=round((received-base)/1e9,3),first_error=first or reason))
    waiting=sorted((issued-ready)/1e9 for issued,ready in q('''SELECT issued_ns,ready_ns FROM work
                JOIN native_tickets USING(token) JOIN native_groups USING(group_id)''') if ready and issued>=ready)
    wait={k:round(waiting[(len(waiting)*n-1)//100],3) if waiting else None for k,n in [('p50',50),('p90',90),('max',100)]}
    return dict(ready_to_issue_s=wait,groups=buckets,phases=phases,worker_checks=dict(zip(('packets','segments','failed','script_ms'),check)),
                longest_retry=max(spans,key=lambda d:d['elapsed_s'],default=None),
                max_retry_generations=max((r['generations'] for r in spans),default=0))
