"""Persistent independent jobs sharing the unchanged 0.5.30 workbook adapter."""
import collections
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from vfl_data import (connect, get, put, guard, js, write_json, digest, load_records,
                      normalize, import_corpus)
from vfl_excel import prepare as capture
from vfl_small import diagnose_core_layout, layout_summary, standard_core_layout
from vfl_jobs import rules_fingerprint, eligible
from vfl_review import review_row_stats
import vfl_recall
import vfl_parallel
import vfl_memory
import vfl_levels
from vfl_packets import (VERSION, SYSTEM, settings, compact_records, candidate_units,
                         byte_limit, identity, validate, strict_loads, measure)

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, units INTEGER NOT NULL, bytes INTEGER NOT NULL,
 state TEXT NOT NULL, payload TEXT NOT NULL, answer TEXT, origin TEXT, error TEXT, parent TEXT);
CREATE INDEX IF NOT EXISTS batch_state ON batches(state);
CREATE TABLE IF NOT EXISTS links(id TEXT PRIMARY KEY, a TEXT, b TEXT, lanes TEXT);
CREATE TABLE IF NOT EXISTS gaps(data TEXT);
CREATE TABLE IF NOT EXISTS calls(id TEXT, at REAL, code TEXT, prompt_tokens INTEGER,
 completion_tokens INTEGER, elapsed REAL);
"""


def prepare(run, source):
    capture(source, run)
    with closing(connect(run)) as db:
        with db:
            put(db, 'small_run', str(run.resolve()))
        diag = diagnose_core_layout(db, run)
        (run/'layout-summary.txt').write_text(layout_summary(db,diag),encoding='utf-8')
        mapping = standard_core_layout(db,run,diag)
        return {'auto_core_layout_confirmed':bool(mapping),
                'blockers':diag['reject_reasons'], 'blocker_count':diag['reject_reason_count'],
                'layout':str(run/'layout-summary.txt'), 'mapping':str(mapping or run/'mapping.draft.json'),
                'next':'plan' if mapping else 'inspect only blocked B–G layout; plan --mapping confirmed.json'}


def verify(db, run):
    guard(db,run)
    config=get(db,'batch_plan')
    if not config or config['epoch']!=get(db,'epoch') or config['record_digest']!=get(db,'record_digest'):
        raise ValueError('no current 0.6 batch plan; prepare and plan before review')
    if config['rules'] != rules_fingerprint():
        raise ValueError('installed rules changed; preserve this run and use original rules or a new run')
    return config


def load_cache(path):
    if not path:
        return {}
    # Only immutable completed packets are eligible. Never alter the previous RUN.
    with closing(sqlite3.connect((path/'state.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as old:
        return {k:a for k,a in old.execute("SELECT id,answer FROM batches WHERE state='done'")}


def add(db, cfg, view, size, cache, parent=None):
    ident=identity(view,cfg['policy'])
    state='pending' if size<=byte_limit(cfg['profile']) else 'blocked'
    answer=origin=None
    if ident in cache:
        value=validate(view,ident,strict_loads(cache[ident]))
        if not any(f['status']=='pending_review' for f in value['issues']):
            state,answer,origin='done',js(value),'reuse'
    error='oversize_single_unit' if state=='blocked' else None
    db.execute('INSERT INTO batches VALUES(?,?,?,?,?,?,?,?,?,?)',
               (ident,view['kind'],len(view['units']),size,state,js(view),answer,origin,error,parent))


def plan(db, run, profile=None, mapping_path=None, aliases=None, reuse=None, native=None):
    guard(db,run)
    if get(db,'batch_plan') or get(db,'review_plan') or get(db,'plan'):
        raise ValueError("plan already exists; resume with status/next, never overwrite an existing run")
    if aliases is not None and not isinstance(aliases,dict):
        raise ValueError("aliases must be an object")
    p=settings(profile if profile is not None else {})
    if reuse and p['model']=='offline':
        raise ValueError('reuse requires an explicit model/deployment version in both profiles')
    path=mapping_path or run/'mapping.confirmed.json'
    if not path.is_file():
        raise ValueError('layout is not confirmed; check layout-summary.txt and supply --mapping')
    mapping=strict_loads(path.read_text(encoding='utf-8-sig'))
    corpus=normalize(db,mapping)
    corpus['sheet_discovery']=mapping.get('sheet_discovery',get(db,'sheet_discovery'))
    import_corpus(db,corpus)
    original=load_records(db)
    keys=eligible(original)
    if not keys:
        raise ValueError('no confirmed Feature or TP; inspect the confirmed mapping')
    records=compact_records(original)
    set_keys=set(keys)
    local=[(k,k) for k,r in records.items() if r['record_key'] in set_keys]
    edges,lanes,gaps=candidate_units(records,aliases)
    recall=vfl_recall.scan(records,edges,gaps,aliases)
    row_stats=review_row_stats(db,original)
    if native:
        p,jobs,extras=vfl_parallel.adaptive_plan(records,local,edges,p,recall,row_stats['source_content_rows'],native)
    else:
        jobs,extras=vfl_recall.allocate(records,local,edges,p,recall)
    edges+=extras
    for proposal in recall['proposals']:
        if proposal['unit']:
            lanes[tuple(proposal['keys'])]={'supplement',proposal['route']}
    rules=rules_fingerprint()
    cfg={'version':VERSION,'rules':rules,'epoch':get(db,'epoch'),'record_digest':get(db,'record_digest'),
         'profile':p,'row_stats':row_stats,'local':len(local),'pair':len(edges),
         'recall':recall['stats'],'recall_hash':digest(recall),'retrieval_limits':len(gaps),'reuse_source':str(reuse.resolve()) if reuse else None,
         'policy':digest([VERSION,rules,SYSTEM,p['model'],aliases,p['output_tokens']])}
    excluded=[]
    if native:
        from vfl_execution import audit_seed
        legacy_chunk=native.pop('legacy_chunk',48)
        native['audit_seed']=audit_seed(native,p,aliases,legacy_chunk)
        edges,excluded,jobs,scope=vfl_levels.scope(records,edges,lanes,gaps,recall,native.get('level','light'),jobs,p,
                {t.casefold():obj.casefold() for obj,terms in (aliases or {}).get('confirmed',{}).items() for t in [obj]+terms})
        cfg.update(pair=len(edges),scope=scope,recall_hash=digest(recall))
        native['planned_batches']=len(jobs)
        native['adaptive_cap']=native.pop('auto_parallel',False)
        if native['adaptive_cap']:
            native['parallel']=20
            from vfl_pacing import start_cap
            from vfl_execution import slices
            native['planned_packets']=sum(1 for view,_ in jobs for _ in slices(view,'review',native.get('short_packets')))
            native['start_cap']=start_cap(native['planned_packets'],native['delivery'])
        else:
            native['start_cap']=native['parallel']
        cfg['native']=native
        cfg['policy']=digest([cfg['policy'],native])
    cfg['object_names']={t.casefold():obj.casefold() for obj,terms in (aliases or {}).get('confirmed',{}).items() for t in [obj]+terms}
    cache=load_cache(reuse)
    db.executescript(SCHEMA)
    if native:
        db.executescript('''
          CREATE TABLE IF NOT EXISTS native_memory(id INTEGER PRIMARY KEY, data TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS native_groups(
            wave INTEGER, group_id TEXT PRIMARY KEY, phase TEXT, issued_ns INTEGER,
            start_ns INTEGER, end_ns INTEGER, result TEXT);
          CREATE TABLE IF NOT EXISTS native_tickets(
            token TEXT PRIMARY KEY, group_id TEXT, batch TEXT, phase TEXT, state TEXT);
          CREATE TABLE IF NOT EXISTS acp_samples(batch TEXT PRIMARY KEY, answer TEXT, differences TEXT, count_diff INTEGER);
        ''')
    with db:
        db.executemany('INSERT INTO links VALUES(?,?,?,?)',
                       ((u,a,b,js(sorted(lanes[(a,b)]))) for u,a,b in edges))
        db.executemany('INSERT INTO gaps VALUES(?)',((js(g),) for g in gaps))
        for view,size in jobs:
            add(db,cfg,view,size,cache)
        if native:put(db,'level_excluded',excluded)
        put(db,'recall_detail',recall)
        put(db,'batch_plan',cfg)
    if native:
        import vfl_queue
        vfl_queue.init(db)
    write_json(run/'batch-plan.json',cfg)
    return status(db,cfg)


def status(db,cfg):
    counts=collections.Counter()
    coverage={k:{'total':cfg[k],'reviewed':0,'blocked':0,'reused':0,'max_bytes':0} for k in ('local','pair')}
    for k,s,n,t,b,reused in db.execute("""SELECT kind,state,count(*),sum(units),max(bytes),
            sum(case when origin='reuse' then units else 0 end) FROM batches GROUP BY kind,state"""):
        counts[s]+=n
        if s=='split':
            continue
        row=coverage[k]
        row['max_bytes']=max(row['max_bytes'],b)
        row['reused']+=reused
        if s=='done':
            row['reviewed']+=t
        elif s=='blocked':
            row['blocked']+=t
    stats=db.execute("""SELECT count(*),sum(prompt_tokens),sum(completion_tokens),
                            max(prompt_tokens),max(completion_tokens) FROM calls""").fetchone()
    unknown=db.execute("""SELECT count(*) FROM cells c LEFT JOIN audit a ON a.cell_key=c.key
                    WHERE c.relevant=1 AND c.col BETWEEN 2 AND 7 AND
                    (a.category IS NULL OR a.category='unknown')""").fetchone()[0]
    checks={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='acp_samples'").fetchone():
        sample=db.execute('SELECT count(*),count(answer),coalesce(sum(count_diff),0) FROM acp_samples').fetchone()
        totals=dict(sample_total=sample[0],sample_done=sample[1],differences=sample[2])
        if cfg.get('native'):
            import vfl_queue
            groups=db.execute("SELECT count(DISTINCT group_id) FROM native_tickets WHERE phase='review'").fetchone()[0]
            checks['scope']=cfg['scope']
            checks['native']=dict(probe_reused=cfg['native'].get('probe_reused',False),**{k:cfg['native'][k] for k in ('host','parallel','packets','rows','sizing','original_batches','planned_batches')},
                                  review_groups=groups,performance=vfl_queue.statistics(db),focus_counts=cfg['native']['focus_counts'],context_bytes_saved=cfg['native']['context_bytes_saved'],memory_summary=vfl_memory.stats(db),**totals,**vfl_parallel.summary(db))
        else:
            sessions=db.execute("SELECT count(DISTINCT session_hash),count(*) FROM acp_turns WHERE kind IN ('local','pair')").fetchone()
            checks['acp']=dict(review_sessions=sessions[0],review_turns=sessions[1],**totals)
    usage=dict(zip(('attempts','prompt_tokens','completion_tokens','peak_prompt','peak_completion'),stats))
    if 'native' in checks:
        host=checks['native']['performance']['host_metrics']
        usage=dict(source='host_reported_only',groups=host['groups'],prompt_tokens=host['prompt_tokens'],
                   completion_tokens=host['completion_tokens'])
    return dict(**checks,version=VERSION,rows=cfg['row_stats']['source_content_rows'],batches=dict(counts),
                coverage=coverage,recall=cfg["recall"],structural_unknown_cells=unknown,retrieval_limits=cfg['retrieval_limits'],
                all_scheduled_reviewed=all(x['total']==x['reviewed'] for x in coverage.values()),
                usage=usage)


def job(db,cfg,ident=None):
    if ident is None:
        row=db.execute("SELECT * FROM batches WHERE state='pending' ORDER BY rowid LIMIT 1").fetchone()
    else:
        row=db.execute("SELECT * FROM batches WHERE id=?",(ident,)).fetchone()
        if row is None:
            raise ValueError('unknown batch ID for this run')
    if row is None:
        return None
    result=dict(row)
    view=json.loads(result.pop('payload'))
    if identity(view,cfg['policy'])!=row['id']:
        raise ValueError('batch identity mismatch')
    return {**result,'view':view}


def submit(db,cfg,answer,origin='file',ticket=None):
    if cfg.get('native') and (origin!='native' or not ticket):
        raise ValueError('Use vfl_native.py to submit native receipts')
    if not isinstance(answer,dict) or not isinstance(answer.get('batch'),str):
        raise ValueError('expected JSON object with batch ID')
    with db:
        db.execute('BEGIN IMMEDIATE')
        item=job(db,cfg,answer['batch'])
        if item['state']=='done' and item['answer']==js(answer):
            return {'accepted':True,'idempotent':True}
        if item['state']!='pending':
            raise ValueError('closed, superseded or blocked batch; use status')
        validate(item['view'],item['id'],answer)
        db.execute("UPDATE batches SET state='done',answer=?,origin=?,error=NULL WHERE id=?",
                   (js(answer),origin,item['id']))
        if origin=='native':
            if not db.execute("UPDATE native_tickets SET state='done' WHERE token=? AND batch=? AND phase='review' AND state='open'",
                              (ticket,item['id'])).rowcount:
                raise ValueError('invalid native review ticket')
        if origin in ('opencode-acp','native'):
            count=db.execute("SELECT count(*) FROM batches WHERE origin=? AND kind=? AND state='done'",
                (origin,item['kind'])).fetchone()[0]
            if (count-1)%20==0:
                db.execute('INSERT INTO acp_samples(batch) VALUES(?)',(item['id'],))
    return dict(accepted=True,batch=item['id'],units=item['units'],issues=len(answer['issues']))


def split(db,cfg,ident,reason='manual_split'):
    with db:
        db.execute('BEGIN IMMEDIATE')
        item=job(db,cfg,ident)
        if item['state']!='pending':
            raise ValueError('only a pending job may be split')
        units=item['view']['units']
        state='blocked' if len(units)==1 else 'split'
        db.execute("UPDATE batches SET state=?,error=? WHERE id=?",(state,reason,ident))
        if state=='split':
            mid=len(units)//2
            rows={r[0]:r for r in item['view']['records']}
            for part in (units[:mid],units[mid:]):
                keys=list(dict.fromkeys(k for unit in part for k in unit[1:]))
                for k in keys:
                    parent=rows[k][1]
                    if parent and parent not in keys:
                        keys.append(parent)
                view=dict(kind=item['kind'],units=part,records=[rows[k] for k in keys])
                add(db,cfg,view,measure(view,cfg['profile']),{},ident)
    return dict(batch=ident,state=state,reason=reason)


def retry(db,cfg,ident):
    with db:
        n=db.execute("""UPDATE batches SET state='pending',error=NULL WHERE id=? AND state='blocked'
                      AND bytes<=?""",(ident,byte_limit(cfg['profile']))).rowcount
        if not n:
            raise ValueError("job not blocked or oversized; raise budget in a new run, never truncate")
    return {'pending':ident}


def results(db,cfg,report,out=None):
    # Verify every leaf at export, including cached receipts. Do not trust completion flags alone.
    records=compact_records(load_records(db))
    eligible_keys={k for k,r in records.items() if r['role'] in ('feature','testpoint') and r['role_status']=='confirmed'}
    pairs={x[0]:x[1:] for x in db.execute('SELECT id,a,b FROM links')}
    covered=set()
    compared=set()
    seen=set()
    flagged=set()
    findings={}
    review_level=cfg.get('scope',{}).get('level','deep')
    filtered=0
    for row in db.execute("SELECT id,state,payload,answer FROM batches WHERE state!='split' ORDER BY rowid"):
        view=json.loads(row['payload'])
        if identity(view,cfg['policy'])!=row['id']:
            raise ValueError('batch identity mismatch at report')
        for u in view['units']:
            if u[0] in seen or (view['kind']=='local' and (u[0] not in eligible_keys or u!=[u[0],u[0]])) or (
                    view['kind']=='pair' and pairs.get(u[0])!=tuple(u[1:])):
                raise ValueError('invalid or overlapping unit coverage')
            seen.add(u[0])
        if row['state']!='done':
            continue
        receipt=validate(view,row['id'],strict_loads(row['answer']))
        for u in view['units']:
            (covered if view['kind']=='local' else compared).add(u[0])
        for issue in receipt['issues']:
            if not vfl_levels.visible(review_level,issue):
                filtered+=1
                continue
            flagged.add(issue['unit'])
            typ,level=issue['type'],issue['status']
            refs=[records[k] for k in issue['refs']]
            keys=[r['record_key'] for r in refs]
            signature=digest([typ,level,sorted(keys),issue['reason']])
            if signature in findings:
                findings[signature]['task_ids'].append(row['id'])
                continue
            priority='P1' if typ=='conflict' and level=='definite' else 'P3' if level=='pending_review' else 'P2'
            findings[signature]=dict(finding_key=signature,type=typ,status=level,priority=priority,
                reason=issue['reason'],task_ids=[row['id']],record_keys=keys,
                evidence=[dict(record_key=r['record_key'],field='text' if r['text'].strip() else 'raw_id',
                               quote=r['text'] if r['text'].strip() else r['raw_id']) for r in refs])
    if seen != eligible_keys | set(pairs) or len(pairs)!=cfg['pair'] or len(eligible_keys)!=cfg['local']:
        raise ValueError('plan is incomplete; refusing to certify coverage')
    progress=status(db,cfg)
    recall=get(db,'recall_detail')
    if digest(recall)!=cfg['recall_hash'] or recall['stats']!=cfg['recall']:
        raise ValueError('retrieval plan integrity failure')
    metrics=vfl_recall.coverage(recall,records,pairs,compared,flagged,progress,out,
        (json.loads(row[0]) for row in db.execute("SELECT data FROM gaps ORDER BY rowid")))
    if cfg.get('scope'):
        omitted=get(db,'level_excluded')
        if digest(omitted)!=cfg['scope']['excluded_hash'] or len(omitted)+len(pairs)!=cfg['scope']['full_pairs']:
            raise ValueError('scope ledger mismatch')
        report['review_scope']=dict(cfg['scope'],filtered_issue_instances=filtered)
        if out:
            write_json(out/'review-scope.json',report['review_scope'])
            with (out/'level-excluded.jsonl').open('w',encoding='utf-8') as f:
                for skipped in omitted:print(js(skipped),file=f)
    report['retrieval_coverage']=metrics
    from vfl_objects import portfolio
    from vfl_text_groups import collect
    obj=portfolio(records,pairs,compared,flagged,cfg.get('object_names',{}))
    report['object_summary']=obj['summary']
    text=collect(list(findings.values()),list(records.values()))
    report['text_groups']=text
    if out:
        write_json(out/'object-coverage.json',obj)
        write_json(out/'text-groups.json',text)
    pending=eligible_keys-covered
    done=not pending and len(compared)==len(pairs)
    rules_valid = cfg['rules']==rules_fingerprint()
    report['rules_integrity']={'valid':rules_valid}
    report['schema_version']='vfl-batch-report/1'
    report['task_details']=[dict(row) for row in db.execute(
        'SELECT id AS task_id,kind,units,state,origin,error FROM batches ORDER BY rowid')]
    clean=review_level=='deep' and done and rules_valid and report['source_integrity']['valid'] and not any(report[k] for k in ('unknown_or_unaudited_cells','uncertain_parent_records',
                                              'candidate_or_unknown_records')) and not cfg['retrieval_limits']
    if metrics['unassigned_high_risk'] or any(g['reviewed']<g['groups'] for g in metrics['groups'].values()):
        clean=False
    acp=progress.get('acp') or progress.get('native')
    if acp:
        from vfl_sessions import discrepancies
        report['disagreements']=discrepancies(db,records)
    if acp and (acp['differences'] or acp['sample_total']!=acp['sample_done']):
        clean=False
    notice=('仅 B–G 已确认记录。截断事件可能重叠，不能换算成漏评数。组代表覆盖不保证组内所有关系均已比较。'
            '仅对已提交的任务记录评审，结果不证明语义完备或设计正确。')
    if cfg.get('scope'):
        s=cfg['scope']
        notice=f"{s['label']}评审。完整候选 {s['full_pairs']} 对，档位未选 {s['excluded_pairs']} 对。"+notice
    report.update(declared_review_complete=clean,review_summary=dict(mode='batch',
                  status='complete_in_declared_scope' if clean else 'incomplete',
                  execution_complete=done,semantic_recall_verified=False,progress=progress,
                  limitations=[notice],model=cfg['profile']['model'],version=VERSION,rules=cfg['rules']),
                  tasks=progress['batches'],pending_record_keys=[records[k]['record_key'] for k in sorted(pending)],
                  locally_reviewed_unique_records=len(covered),findings=list(findings.values()),
                  involved_unique_records=len({k for f in findings.values() for k in f['record_keys']}),
                  finding_groups=len(findings))
    report['scope_notice']=('有 '+str(report['pending_g_only_count'])+' 条 G-only 说明待确认，未计入正式测试点。'+notice)
