"""Compare 0.8.3 VFL batch profiles without launching OpenCode or printing workbook content."""
import argparse, json, sqlite3, sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workflow',type=Path,default=Path(__file__).resolve().parents[1])
group=p.add_mutually_exclusive_group(required=True)
group.add_argument('--source',type=Path)
group.add_argument('--run',type=Path)
p.add_argument('--model',default='internal/test',help='only affects request size, no model is called')
p.add_argument('--host',choices=('codeagent','opencode','native'),default='codeagent')
p.add_argument('--level',choices=('light','medium','deep'))
p.add_argument('--delivery',choices=('sync','async','auto'))
p.add_argument('--slot-mib',type=int)
p.add_argument('--short-packets',action='store_true')
p.add_argument('--parallel',type=int,choices=range(1,21))
a=p.parse_args()
wf=a.workflow.resolve()
sys.path.insert(0,str(wf/'scripts'))
import vfl_batch_store as store
from vfl_data import get,load_records
from vfl_recall import allocate
from vfl_parallel import adaptive_plan, distribute
from vfl_queue import build
import vfl_execution as execution
from vfl_focus import subset
import vfl_memory
from vfl_packets import settings,byte_limit,VERSION
from vfl_jobs import eligible

if VERSION!='0.8.3':
    p.error('Requires vfl-workflow 0.8.3')
profiles=[wf/'assets/batch-profile-wide.json']+[wf/'assets'/('glm-200k-'+n+'k.json') for n in ('8','16','24','32')]
def inspect(run):
    uri=(run/'state.sqlite3').resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        cfg=get(db,'batch_plan')
        if not cfg or cfg.get('version')!=VERSION:
            p.error('Expected a planned 0.8.3 run')
        original=load_records(db)
        records=store.compact_records(original)
        keys=set(eligible(original))
        units={'local':[(k,k) for k,r in records.items() if r['record_key'] in keys],
               'pair':list(map(tuple,db.execute('SELECT id,a,b FROM links ORDER BY rowid')))}
        if any(len(units[k])!=cfg[k] for k in units):
            p.error('Incomplete plan')
        recall=get(db,'recall_detail')
        model=cfg['profile']['model']
        if not model.startswith(('cli:opencode:','native:')):
            model='cli:opencode:'+a.model
        if a.run:
            remaining=0
            known=True
            for k in units:
                pending=db.execute("SELECT count(*) FROM batches WHERE kind=? AND state='pending'",(k,)).fetchone()[0]
                n,avg=db.execute("""SELECT count(*),avg(c.elapsed) FROM calls c JOIN batches b ON c.id=b.id
                                 WHERE c.code='ok' AND b.kind=? AND b.state='done'""",(k,)).fetchone()
                print(k,'successful_calls',n,'mean_sec',round(avg,2) if n else None,'pending',pending)
                if pending and n<3:
                    known=False
                remaining+=pending*(avg or 0)
            print('First pass remaining minutes (successes only, excludes rechecks):',round(remaining/60,1) if known else 'insufficient samples')
    import vfl_pacing,vfl_levels
    native=cfg.get('native') or {}
    level=a.level or native.get('level','light')
    if a.run and cfg.get('scope'):
        if a.level and level!=cfg['scope']['level']:
            p.error('Use --source to preview a different level')
        print('Frozen scope',json.dumps(cfg['scope'],ensure_ascii=False))
        print('Confirmed records',cfg['local'],'candidate pairs',cfg['pair'])
        return
    opts={'auto_profile':True,'packets':3,'delivery':a.delivery if a.delivery in ('sync','async') else ('async' if a.host=='opencode' else 'sync')}
    tag=cfg['profile']['model'] if cfg.get('native') else 'native:'+a.host+':host-default'
    initial=settings({**json.loads(profiles[2].read_text(encoding='utf-8')),'model':tag})
    initial,planned,_=adaptive_plan(records,units['local'],units['pair'][:cfg['recall']['baseline_pairs']],
                                    initial,recall,cfg['row_stats']['source_content_rows'],opts)
    edges,lanes,gaps=store.candidate_units(records,{})
    for it in recall['proposals']:
        if it['unit']:lanes[tuple(it['keys'])]={'supplement',it['route']}
    full=[tuple(u) for view,_ in planned if view['kind']=='pair' for u in view['units']]
    full.sort(key=lambda r:int(r[0][1:]))
    selected,_,planned,scope=vfl_levels.scope(records,full,lanes,gaps,recall,level,planned,initial)
    print('Scope',json.dumps(scope,ensure_ascii=False))
    if level!='deep':opts.pop('focus_counts',None);opts.pop('context_bytes_saved',None)
    opts['planned_batches']=len(planned)
    opts['short_packets']=a.short_packets
    opts['unit_cap']=vfl_pacing.initial_cap(opts,'review')
    queue=[]
    blocked=0
    for view,size in planned:
        if size>byte_limit(initial):
            blocked+=1
            continue
        index={u[0]:u for u in view['units']}
        for ids,score in execution.slices(view,'review',a.short_packets,opts['unit_cap']):
            sub=subset(view,[index[k] for k in ids])
            cost=len(build(sub,'0'*20,32)[1].encode())+initial['output_tokens']+1024
            queue.append((len(queue),view['kind'],cost,len(ids),False,score))
    queue=[item[:-1] for item in sorted(queue,key=lambda x:-x[-1])]
    opts['execution_packets']=len(queue)
    opts['parallel']=a.parallel or 20
    d=vfl_memory.decide(vfl_memory.sample(),opts['parallel'],slot=a.slot_mib or 256)
    print(vfl_memory.describe(d['memory'])+'。'+vfl_memory.explain(d)+'。以下按当前可用内存估算。')
    opts['configured_cap']=opts['parallel']
    opts['parallel']=d['limit']
    widths=[]
    start=vfl_pacing.start_cap(len(queue),opts['delivery'])
    while queue and opts['parallel']:
        width=min(opts['parallel'],a.parallel or min(20,start+2*len(widths)))
        assignments=execution.distribute(queue[:width*opts['packets']+1],opts,initial,width,'review')
        if not assignments:
            blocked+=len(queue)
            break
        widths.append(len(set(assignments.values())))
        queue=[x for x in queue if x[0] not in assignments]
    print('固定首轮任务上限的估计，实际运行会按回写速度调整，未包含复评。')
    print('Default native estimate (initial review only)',json.dumps({**opts,'waves':len(widths) if opts['parallel'] else None,
        'groups':sum(widths),'blocked':blocked,'first_wave_groups':widths[0] if widths else 0}))
    print('Confirmed records',len(units['local']),'candidate pairs',len(selected),'retrieval limits',cfg['retrieval_limits'])
    if level!='deep':return
    print('profile local_jobs pair_jobs total_jobs blocked peak_request_bytes base added extra_pairs waiting_high_risk')
    for path in profiles:
        profile=settings({**json.loads(path.read_text(encoding='utf-8')),'model':model})
        blocked=peak=0
        jobs={'local':0,'pair':0}
        plan,extra=allocate(records,units['local'],units['pair'][:cfg['recall']['baseline_pairs']],profile,recall)
        for view,size in plan:
            jobs[view['kind']]+=1
            peak=max(peak,size)
            blocked+=int(size>byte_limit(profile))
        stats=recall['stats']
        print(path.stem,*jobs.values(),len(plan),blocked,peak,stats['base_batches'],stats['added_batches'],
              len(extra),stats['unassigned_high_risk'])

if a.run:
    inspect(a.run)
else:
    with TemporaryDirectory() as tmp:
        run=Path(tmp)/'preview'
        layout=store.prepare(run,a.source)
        if not layout['auto_core_layout_confirmed']:
            p.error('Use a confirmed, planned 0.8.3 --run for nonstandard layouts')
        with closing(store.connect(run)) as db:
            store.plan(db,run,json.loads(profiles[0].read_text(encoding='utf-8')))
        inspect(run)
