"""Use only completed groups and local snapshots. Never cancel a slow worker."""
import json, math, time

SCHEMA="""
CREATE TABLE base_cost(id INTEGER PRIMARY KEY,cost INTEGER);
CREATE TABLE balanced(id INTEGER PRIMARY KEY);
CREATE TABLE flow_sample(group_id TEXT PRIMARY KEY, cap INTEGER, kind TEXT, speed REAL, delay REAL);
CREATE TABLE flow_change(seq INTEGER PRIMARY KEY, start_id INTEGER, old_cap INTEGER, new_cap INTEGER);
CREATE TABLE pacing(wave INTEGER PRIMARY KEY, phase TEXT, unit_cap INTEGER, sample_n INTEGER,
  seconds_per_unit REAL, packet_splits INTEGER, slot_mib INTEGER, cap INTEGER, feedback TEXT);
CREATE TABLE receipt_rescue(part TEXT PRIMARY KEY, origin TEXT);
CREATE TABLE repair_wire(token TEXT PRIMARY KEY, full_bytes INTEGER, sent_bytes INTEGER, extra_records INTEGER);
CREATE TABLE resume_once(group_id TEXT PRIMARY KEY, missing INTEGER, at_ns INTEGER);
CREATE TABLE saved_parts(part TEXT PRIMARY KEY, raw BLOB);
"""


def slot(opts,previous,snapshot):
    if not opts.get('adaptive_memory'):
        return opts['slot_mib']
    if not previous:
        return 256
    prior=previous['slot_mib']
    old=previous['memory']
    if snapshot.get('pressure') in ('warning','critical'):
        return max(512,prior)
    # A drop is system-wide, not attributed to the agent. Inflate the budget
    # immediately, relax it only after nontrivial waves with stable headroom.
    if not previous['issued']:
        return min(prior,512)
    change=[]
    for field in ('available_mib','effective_available_mib'):
        if snapshot.get(field) is None or old.get(field) is None:
            return prior
        change.append(old[field]-snapshot[field])
    estimate=math.ceil(max(change)*1.25/previous['issued'])
    if estimate>prior:
        return min(8192,max(256,estimate))
    if previous['issued']>=3 and estimate<=prior//2 and snapshot.get('pressure')=='normal':
        return max(128,prior-64)
    return prior


def initial_cap(opts,phase):
    if opts.get('delivery')=='async' or opts.get('rows',0)<=350:
        return 96 if phase=='audit' else 144 if opts.get('short_packets') else 200
    return 64 if phase=='audit' else 128


def estimate(db,opts,phase):
    base=initial_cap(opts,phase)
    # Only a single initial request per group gives a useful time per unit.
    samples=[]
    for g in db.execute("""SELECT g.group_id,g.start_ns,g.end_ns,w.ids,w.attempt,w.state
            FROM native_groups g JOIN native_tickets t USING(group_id) JOIN work w USING(token)
            WHERE g.phase=? AND g.result='observed' GROUP BY g.group_id HAVING count(*)=1
            ORDER BY g.wave DESC,g.rowid DESC LIMIT 40""",(phase,)):
        if not g[4] and g[5]=='done':
            n=len(json.loads(g[3]))
            elapsed=(g[2]-g[1])/1e9
            if n>=16 and elapsed>=30:
                samples.append(elapsed/n)
    if phase=='review' and opts.get('rows',0)>350 and opts.get('delivery')=='sync':
        # A successful short pilot allows returning to normal packing. Unknown
        # timestamps never count as evidence of fast inference.
        recent=list(db.execute('''SELECT g.result,g.start_ns,g.end_ns,w.state FROM native_groups g
           JOIN native_tickets t USING(group_id) JOIN work w USING(token)
           WHERE g.phase='review' AND g.result!='pending' ORDER BY g.wave DESC LIMIT 8'''))
        if len(recent)>=3 and all(r[0]=='observed' and r[3]=='done' and r[2]-r[1]<600*10**9 for r in recent):
            base=144 if opts.get('short_packets') else 200
    if not samples or opts.get('delivery')=='async':
        return base,len(samples),None
    pace=sorted(samples)[math.ceil(.75*len(samples))-1]
    if len(samples)<3 and max(samples)<30:
        return base,len(samples),round(pace,3)
    return max(32,min(base,int(900/pace))),len(samples),round(pace,3)


def rebalance(db,phase,cap,width):
    # Only repartition unissued, first-attempt packets. Do not mutate logical batches.
    split=0
    for row in list(db.execute("""SELECT id,batch,ids,priority,ready_ns FROM work
        WHERE phase=? AND state='ready' AND token IS NULL AND attempt=0
        ORDER BY priority DESC,id LIMIT ?""",(phase,width))):
        ident,batch,raw,priority,stamp=row
        ids=json.loads(raw)
        count=math.ceil(len(ids)/cap)
        if count<=1:
            continue
        for i in range(count):
            piece=ids[i*len(ids)//count:(i+1)*len(ids)//count]
            score=priority if i==0 else round(priority*len(piece)/len(ids))
            if i==0:
                db.execute('UPDATE work SET ids=?,priority=? WHERE id=?',(json.dumps(piece),score,ident))
            else:
                db.execute('INSERT INTO work(batch,phase,ids,priority,ready_ns,attempt) VALUES(?,?,?,?,?,0)',
                           (batch,phase,json.dumps(piece),score,stamp))
                split+=1
    return split


def feedback(db,opts):
    # Only compare full synchronous waves in the same phase. No feedback on
    # sparse, incomplete, rate-limited or otherwise unmeasurable samples.
    if opts.get('delivery')=='async' and opts.get('adaptive_cap'):
        return async_feedback(db)
    if opts.get('delivery')!='sync' or not opts.get('adaptive_cap'):
        return 'fixed_or_async'
    waves=list(db.execute('SELECT wave,phase,cap FROM pacing ORDER BY wave DESC LIMIT 2'))
    if len(waves)<2 or waves[0][1]!=waves[1][1]:
        return 'warmup'
    rates=[]
    for wave,_,cap in waves:
        data=db.execute("""SELECT count(DISTINCT group_id),min(start_ns),max(end_ns),
            sum(accepted),sum(g.result!='observed' OR w.attempt>0 OR p.error IS NOT NULL)
            FROM native_groups g JOIN native_tickets t USING(group_id) JOIN work w USING(token)
            JOIN pieces p USING(token) WHERE g.wave=?""",(wave,)).fetchone()
        if data[0]!=cap or data[4] or not data[1] or data[2]-data[1]<60*10**9:
            return 'insufficient'
        rates.append(data[3]*1e9/(data[2]-data[1]))
    if waves[0][2]>waves[1][2] and rates[0]<.75*rates[1]:
        db.execute('UPDATE limits_state SET cap=min(cap,?),healthy=0',(waves[1][2],))
        return 'lower_throughput'
    return 'measured'


def summary(db):
    result={}
    for field,query in {
        'rescued':"SELECT origin,count(*) FROM receipt_rescue GROUP BY origin",
        'recovery_wire':"SELECT count(*) AS packets,coalesce(sum(full_bytes),0) AS full_bytes,coalesce(sum(sent_bytes),0) AS sent_bytes FROM repair_wire",
        'resumes':"SELECT count(*) AS groups,coalesce(sum(missing),0) AS segments FROM resume_once",
        'sizing':"SELECT count(*) AS waves,coalesce(sum(packet_splits),0) AS extra_packets,min(slot_mib) AS min_slot_mib,max(slot_mib) AS max_slot_mib FROM pacing"
    }.items():
        cur=db.execute(query)
        result[field]=dict(cur) if field=='rescued' else dict(cur.fetchone())
    result['adaptive_splits']=db.execute('SELECT count(*)/2 FROM balanced').fetchone()[0]
    return result


def start_cap(packets,delivery):
    # The queue enforces real ready count and system headroom separately.
    if delivery!='async':
        return 8
    return max(1,min(16,packets))


def remaining(db):
    import time
    first,done=db.execute("""SELECT min(issued_ns),count(DISTINCT CASE WHEN g.result='observed' THEN g.group_id END)
        FROM native_groups g""").fetchone()
    if not first or done<3:
        return None
    elapsed=(time.time_ns()-first)/1e9
    if elapsed<60:
        return None
    n=db.execute('SELECT coalesce(sum(accepted),0) FROM pieces').fetchone()[0]
    left=sum(len(json.loads(r[0])) for r in db.execute("SELECT ids FROM work WHERE state IN ('ready','active')"))
    return math.ceil(elapsed*left/(60*n)) if n and left else None


def async_feedback(db):
    """Compare like-for-like first passes at different admission levels, once per sample."""
    import statistics
    now_cap,until,strikes=db.execute('SELECT cap,until_ns,strikes FROM limits_state').fetchone()
    new=False
    for gid,cap,kind,start,end,issued,n in db.execute("""
        SELECT g.group_id,p.cap,b.kind,g.start_ns,g.end_ns,g.issued_ns,group_concat(w.ids,'|')
        FROM native_groups g JOIN pacing p USING(wave) JOIN native_tickets t USING(group_id)
        JOIN work w USING(token) JOIN batches b ON b.id=w.batch
        WHERE g.phase='review' AND g.result='observed' AND NOT EXISTS
        (SELECT 1 FROM flow_sample s WHERE s.group_id=g.group_id)
        GROUP BY g.group_id HAVING max(w.attempt)=0 AND min(w.state='done')=1 AND count(DISTINCT b.kind)=1"""):
        n=sum(len(json.loads(ids)) for ids in n.split('|'))
        if end-start<30*10**9 or n<16:
            continue
        db.execute('INSERT INTO flow_sample VALUES(?,?,?,?,?)',(gid,cap,kind,n*1e9/(end-issued),(start-issued)/1e9))
        new=True
    if not new or strikes or until>time.time_ns():
        return 'async_hold'
    last=db.execute('SELECT coalesce(max(start_id),0) FROM flow_change').fetchone()[0]
    for lane in ('local','pair'):
        history={}
        for cap,speed in db.execute('SELECT cap,speed FROM flow_sample WHERE rowid>? AND kind=? AND cap<=? ORDER BY rowid DESC LIMIT 48',(last,lane,now_cap)):
            history.setdefault(cap,[]).append(speed)
        if len(history.get(now_cap,[]))<4:
            continue
        lower=max((k for k,v in history.items() if k<now_cap and len(v)>=4),default=0)
        if lower and now_cap*statistics.median(history[now_cap]) < .75*lower*statistics.median(history[lower]):
            db.execute('INSERT INTO flow_change(start_id,old_cap,new_cap) SELECT max(rowid),?,? FROM flow_sample',(now_cap,lower))
            db.execute('UPDATE limits_state SET cap=?,healthy=0,strikes=1',(lower,))
            return 'async_lower_throughput'
    return 'async_measured'


def prioritize(db):
    """Scale immutable complexity weights by measured seconds per cost point.
    Split only extreme unissued first attempts. No change to coverage, active groups or receipt IDs."""
    import statistics

    db.execute("""INSERT OR IGNORE INTO base_cost SELECT id,priority FROM work
                  WHERE phase='review' AND attempt=0""")
    rates={}
    for lane,seconds,cost in db.execute("""SELECT b.kind,(g.end_ns-g.start_ns)/1e9,sum(c.cost)
           FROM native_groups g JOIN native_tickets t USING(group_id)
           JOIN work w USING(token) JOIN batches b ON b.id=w.batch JOIN base_cost c ON c.id=w.id
           WHERE g.phase='review' AND g.result='observed'
           GROUP BY g.group_id HAVING count(*)=1 AND min(w.state='done')=1
           ORDER BY g.wave DESC LIMIT 48"""):
        if seconds>=30 and cost:
            rates.setdefault(lane,[]).append(seconds/cost)
    scale={k:statistics.median(v) for k,v in rates.items() if len(v)>=3}
    if not scale:
        return
    default=statistics.median(scale.values())
    # Keep other lanes comparable until calibrated. Never split a packet repeatedly.

    for ident,raw,kind,cost in list(db.execute("""SELECT w.id,w.ids,b.kind,c.cost FROM work w
           JOIN base_cost c ON w.id=c.id JOIN batches b ON b.id=w.batch
           WHERE w.state='ready' AND w.token IS NULL AND w.attempt=0 AND w.phase='review'""")):
        seconds=cost*scale.get(kind,default)
        ids=json.loads(raw)
        priority=round(seconds*10)
        db.execute('UPDATE work SET priority=? WHERE id=?',(priority,ident))
        if kind not in scale or seconds<=2100 or len(ids)<64 or db.execute('SELECT 1 FROM balanced WHERE id=?',(ident,)).fetchone():
            continue
        mid=len(ids)//2
        a=round(cost*mid/len(ids))
        db.execute('UPDATE base_cost SET cost=? WHERE id=?',(a,ident))
        db.execute('UPDATE work SET ids=?,priority=? WHERE id=?',(json.dumps(ids[:mid]),priority//2,ident))
        second=db.execute("""INSERT INTO work(batch,phase,ids,priority,ready_ns,attempt)
            SELECT batch,phase,?,?,ready_ns,0 FROM work WHERE id=?""",(json.dumps(ids[mid:]),priority-priority//2,ident)).lastrowid
        db.execute('INSERT INTO base_cost VALUES(?,?)',(second,cost-a))
        db.executemany('INSERT INTO balanced VALUES(?)',[(ident,),(second,)])
