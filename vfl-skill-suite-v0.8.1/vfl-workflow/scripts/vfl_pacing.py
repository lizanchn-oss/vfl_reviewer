"""Use only completed groups and local snapshots. Never cancel a slow worker."""
import json, math

SCHEMA="""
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
    return result
