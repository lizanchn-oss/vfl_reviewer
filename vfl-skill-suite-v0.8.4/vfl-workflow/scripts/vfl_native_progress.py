"""Read-only native progress. Do not read workbook content or acknowledge receipts."""
from contextlib import closing
from pathlib import Path
import sqlite3
import vfl_memory as mem
import time
from vfl_data import get, js


def stamp(path):
    try:
        return path.stat().st_mtime_ns if path.is_file() and not path.is_symlink() else 0
    except OSError:
        return 0


def age(now,then):
    return max(0,(now-then)//1_000_000_000) if then else None


def snapshot(run):
    r=_snapshot(run)
    memory=mem.sample()
    r['memory']=memory
    r['user_update']+=mem.describe(memory)+'。'
    prev=r.get('last_dispatch')
    if prev:
        r['user_update']+=f"在途 {len(r['active'])} 组，上次新增 {prev['issued']} 组，并发上限 {prev['cap']} 组。" 
        if not prev['limit']:
            r['user_update']+='派发已暂停，等待主代理复查内存。'
        from vfl_pacing import slot
        settings=r.pop('memory_opts',{})
        if settings:
            r['preview_slot_mib']=slot(settings,r.pop('previous_sample'),memory)
        r['preview_limit']=mem.decide(memory,prev['cap'],active=len(r['active']),unstarted=r['unstarted'],slot=r.get('preview_slot_mib',prev['slot_mib']))['limit']
        if not r['preview_limit'] and len(r['active'])<prev['cap']:
            r['user_update']+='当前内存偏紧，下一次派发前将重新检测。'
    if prev and r.get('rate'):
        r['preview_limit']=min(r['preview_limit'],r['rate']['slots'])
    return r


def _snapshot(run):
    run=Path(run).resolve()
    dbfile=run/'state.sqlite3'
    if not dbfile.is_file():
        root=run.with_name(run.name+'.native-probe')
        sent=stamp(root/'task.json')
        if not sent:
            return dict(action='not_started',user_update='尚未找到本次任务，检查 RUN 路径。')
        replied=any(stamp(f) for f in root.glob('*.reply.json'))
        return dict(action='progress',phase='probe',written=int(replied),
                    user_update='合成自检已写回，等待校验。' if replied else '合成自检已准备，尚未收到回执。')
    with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='native_groups'").fetchone():
            return dict(action='unavailable',user_update='原生调度尚未就绪，请查看主代理的解析或表头确认结果。')
        plan=get(db,'batch_plan')
        if not plan or not plan.get('native'):
            return dict(action='unavailable',user_update='尚未建立原生评审计划。')
        done,total,blocked=db.execute("""SELECT sum(state='done'),sum(state!='split'),sum(state='blocked')
                                          FROM batches""").fetchone()
        checks,checked=db.execute('SELECT count(*),count(answer) FROM acp_samples').fetchone()
        wave=db.execute('SELECT max(wave) FROM native_groups').fetchone()[0]
        groups=[]
        outstanding=[]
        unstarted=0
        isolated=db.execute("SELECT count(*) FROM work WHERE state='isolated'").fetchone()[0]
        now=time.time_ns()
        phase='review'
        for g in db.execute("SELECT * FROM native_groups WHERE wave=? OR result='pending' ORDER BY rowid",(wave,)):
            phase=g['phase']
            root=run/'native'/g['group_id']
            tickets=list(db.execute("""SELECT p.part AS token, CASE WHEN p.answer IS NOT NULL AND p.error IS NULL THEN 'done'
                 WHEN t.state='open' THEN 'open' ELSE 'closed' END AS state FROM native_tickets t
                 JOIN pieces p USING(token) WHERE group_id=? ORDER BY p.rowid""",
                                    (g['group_id'],)))
            issued=g['issued_ns']
            start=stamp(root/'started.txt')
            if start<issued:
                start=0
            if g['result']=='pending':
                outstanding.append(g['group_id'])
                unstarted+=int(not start)
            accepted=sum(t['state']=='done' for t in tickets)
            active=[t for t in tickets if t['state']=='open']
            replies=[stamp(root/(t['token']+'.reply.json')) for t in tickets]
            files=sum(t['state']=='open' and n>=issued for t,n in zip(tickets,replies))
            latest=max(issued,start,*replies)
            if not active:
                state='verified' if accepted==len(tickets) else 'closed'
            elif files==len(active):
                state='written'
            elif files or accepted:
                state='partial'
            elif start:
                state='started'
            else:
                state='waiting'
            groups.append(dict(group=len(groups)+1,id=g["group_id"],wave=g["wave"],state=state,packets=len(tickets),
                               verified=accepted,written_unverified=files,
                               since_issued_sec=age(now,issued),since_start_sec=age(now,start),
                               since_activity_sec=age(now,latest)))
        labels={'verified':'已校验','closed':'已拆分或阻塞','written':'已写回待校验','partial':'部分写回',
                'started':'已记录启动','waiting':'未见启动标记'}
        details=[]
        for g in groups:
            label=labels[g['state']]
            written=g['verified']+g['written_unverified']
            info=f"组{g['group']} {label} {written}/{g['packets']}"
            if g['state'] in ('waiting','started','partial'):
                info+=f"（{g['since_activity_sec']} 秒无新文件记录）"
            details.append(info)
        s=plan.get('scope')
        label=f"{s['label']}评审，关系计划 {s['scheduled_pairs']}/{s['full_pairs']} 对。" if s else ''
        head=label+f"第 {wave or 0} 轮，初审已校验 {done}/{total} 批，复评已校验 {checked}/{checks} 批"
        if len(groups)>5:
            details=[f"{label} {sum(x['state']==state for x in groups)} 组" for state,label in labels.items()
                     if any(x['state']==state for x in groups)]
        if groups:
            head+=f"，所列任务已写 {sum(g['written_unverified']+g['verified'] for g in groups)}/{sum(g['packets'] for g in groups)} 段"
        if isolated:
            head+=f'，已隔离 {isolated} 项任务'
        if blocked:
            head+=f'，阻塞 {blocked} 批'
        if not any(g['state'] not in ('verified','closed') for g in groups):
            if done==total and checked==checks:
                head+='，计划内回执已收齐'
            else:
                head+='，等待下一步调度'
        prev=mem.last(db) if db.execute("SELECT 1 FROM sqlite_master WHERE name='native_memory'").fetchone() else None
        dispatch={k:prev[k] for k in ('issued','cap','limit','reason','slot_mib')} if prev else None
        rate=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='limits_state'").fetchone():
            import vfl_throttle
            rate=vfl_throttle.budget(db,plan['native'],len(outstanding))
            head+=f"，动态并发目标 {rate['adaptive_cap']} 组"
            if rate['wait_seconds']:
                head+=f"，限流等待 {rate['wait_seconds']} 秒"
        eta=None
        delivery=plan['native'].get('delivery','sync')
        if rate and db.execute("SELECT 1 FROM sqlite_master WHERE name='flow_sample'").fetchone():
            from vfl_pacing import remaining
            eta=remaining(db)
            head+=('，异步逐组补位' if delivery=='async' else '，同步整轮交回')
            if eta is not None:
                head+=f'，按已收取速度估计已排任务剩余约 {eta} 分钟'
        return dict(action='progress',phase=phase,rate=rate,delivery=delivery,eta_minutes=eta,
                    memory_opts={k:plan['native'].get(k) for k in ('adaptive_memory','slot_mib')} if prev else {},
                    previous_sample=prev,active=outstanding,unstarted=unstarted,isolated=isolated,last_dispatch=dispatch,wave=wave,done=done,total=total,blocked=blocked,
                    sample_done=checked,sample_total=checks,groups=groups,
                    user_update='。'.join([head,'，'.join(details)]).rstrip('。')+'。')


def watch(run,seconds):
    """Bounded terminal stream. Never hold the database open while waiting."""
    deadline=time.monotonic()+seconds
    previous=None
    next_heartbeat=0
    while True:
        r=snapshot(run)
        now=time.monotonic()
        key=(r.get('preview_limit'),r.get('wave'),r.get('done'),r.get('sample_done'),r.get('written'),
             tuple((x['state'],x['written_unverified']) for x in r.get('groups',[])))
        if key!=previous or now>=next_heartbeat or now>=deadline:
            print(js(r),flush=True)
            previous=key
            next_heartbeat=now+30
        if now>=deadline or r['action']!='progress':
            return
        time.sleep(min(2,deadline-now))


def update(r):
    """Short text the host must display before it blocks on native task calls."""
    action=r['action']
    if action=='resume_missing':
        return f"有 {len(r['resume'])} 组需原会话补交缺段，已有回执已冻结。仅恢复原任务一次，结束后按 return_again 收取。"
    if action=='rate_hold':
        return f"限流暂停新增，仍有 {len(r['active'])} 组在途，初审 {r['done']}/{r['total']} 批，复评 {r['sample_done']}/{r['sample_total']} 批。已写入的有效判断保留。"
    if action=='wait':
        return f"仍有 {len(r['active'])} 组在途，初审已校验 {r['done']}/{r['total']} 批，复评 {r['sample_done']}/{r['sample_total']} 批。确认子任务已结束后用 --returned 加组号收取，勿重复派发。"
    if action=='continue':
        return '单个请求超出上下文预算，已隔离。继续运行原命令处理其余任务。'
    if action=='memory_hold':
        text='暂缓自检和解析。' if r['phase']=='prepare' else (
            f"初审已校验 {r['done']}/{r['total']} 批，复评已校验 {r['sample_done']}/{r['sample_total']} 批。已保留进度。")
        return text+'暂停派发，30 至 60 秒后用原命令复查。'
    if action in ('delegate','repair'):
        if r['phase']=='probe':
            return '先用一组模拟数据验证子代理的读写和判断能力，尚未读取业务表。'
        n=len(r['tasks'])
        label='初审' if r['phase']=='review' else '独立复评'
        lead='本轮需修正回执。' if action=='repair' else ''
        mode=f'将同时派发 {n} 组' if n>1 else '本轮仅需派发 1 组'
        line=f"{r['rows']} 行，第 {r['wave']} 轮{label}，{mode}。初审已校验 {r['done']}/{r['total']} 批"
        if r['phase']=='audit':
            line+=f"，复评已校验 {r['sample_done']}/{r['sample_total']} 批"
        if r.get('previous_timing') in ('no_overlap','partial'):
            line+='。上次多组任务未观察到全组重叠，需核对宿主调度'
        if r.get('failed_checkpoints'):
            line+=f"。有 {r['failed_checkpoints']} 段未通过，已保留其余有效回执"
        if r.get('isolated'):
            line+=f"。隔离任务 {r['isolated']} 项"
        return lead+line+'。'
    if action in ('finished','blocked','partial','status'):
        a=r['native']
        head={'finished':'计划内任务已收齐','blocked':'有阻塞任务','partial':'阶段报告','status':'当前进度'}[action]
        return (f"{head}。初审已校验 {r['batches'].get('done',0)}/{sum(r['batches'].values())-r['batches'].get('split',0)} 批，"
                f"复评已校验 {a['sample_done']}/{a['sample_total']} 批，分歧 {a['differences']} 项。")
    return {'probe_passed':'合成自检通过。','layout_needs_confirmation':'已暂停，表头映射需要确认。'}.get(action,'调度已暂停，请查看原因并保留现有任务。')
