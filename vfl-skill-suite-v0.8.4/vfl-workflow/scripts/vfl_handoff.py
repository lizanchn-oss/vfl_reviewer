"""Recover only missing files in the original host session, at most once."""
from pathlib import Path
import time
from vfl_data import write_json
from vfl_receipts import MAX_BYTES
import vfl_memory as mem
import vfl_throttle as throttle
from vfl_pacing import slot


def resume(db,cfg,run,args):
    if not args.returned or args.split or args.limited or args.metrics:
        raise ValueError('resume_missing_requires_returned_only')
    opts=cfg['native']
    ids=set()
    for value in args.returned:
        column='wave' if value.isdecimal() else 'group_id'
        found=list(db.execute('SELECT group_id,result FROM native_groups WHERE '+column+'=?',(value,)))
        if not found:
            raise ValueError('unknown_returned_group')
        ids.update(g for g,state in found if state=='pending')
    before=mem.last(db)
    snap=mem.sample()
    active=db.execute("SELECT count(*) FROM native_groups WHERE result='pending'").fetchone()[0]-len(ids)
    limit=mem.decide(snap,opts['parallel'],active=active,unstarted=active,slot=slot(opts,before,snap))
    room=min(limit['limit'],throttle.budget(db,opts,active)['slots'])
    tasks=[]
    with db:
        for gid in sorted(ids):
            if len(tasks)>=room:break
            if db.execute('SELECT 1 FROM resume_once WHERE group_id=?',(gid,)).fetchone():
                continue
            folder=run/'native'/gid
            if folder.is_symlink() or folder.parent.is_symlink():
                raise ValueError('unsafe_group')
            files={}
            locked=[]
            for token,key,lo,hi in db.execute("""SELECT token,part,lo,hi FROM pieces JOIN native_tickets USING(token)
                    WHERE group_id=? ORDER BY token,lo""",(gid,)):
                path=folder/(key+'.reply.json')
                first=folder/(key+'.first')
                if path.is_symlink() or first.is_symlink():
                    raise ValueError('unsafe_reply')
                if path.is_file():
                    if path.stat().st_size<=MAX_BYTES:
                        locked.append((key,path.read_bytes()))
                elif not (opts.get('worker_check') and first.is_file()):
                    files.setdefault(token,[]).append(dict(batch=key,first=lo+1,last=hi,reply=str(path)))
            n=sum(map(len,files.values()))
            # Never reopen a fully absent group, or a long failed chain.
            if not locked or n==0 or n>3:continue
            db.executemany('INSERT INTO saved_parts VALUES(?,?)',locked)
            db.execute('INSERT INTO resume_once VALUES(?,?,?)',(gid,n,time.time_ns()))
            path=folder/'missing.json'
            if path.is_symlink():raise ValueError('unsafe_resume_path')
            write_json(path,dict(group=gid,instructions='沿用本组原会话。仅补交此清单所列缺段，不改已有文件。只提交你已实际完成的判断。不确定则回复 BLOCKED。禁止命令、联网、委派。',files=[
                dict(request=str(folder/(token+'.request.json')),checkpoints=cs) for token,cs in files.items()]))
            tasks.append(dict(group=gid,manifest=str(path)))
    if tasks:
        return dict(action='resume_missing',resume=tasks,return_again=['--returned',*args.returned],
                    scope=cfg['scope'],decision=limit)
