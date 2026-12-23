"""Exercise the native 0.8.0 queue with deterministic pressure, one lost review and one bad audit."""
import sys,json,hashlib
from pathlib import Path
import test_memory_066 as sim
import test_native_064 as h
from vfl_data import js,file_hash


def exercise(n):
    c=sim.Queue('test_multi_wave')
    c.setUp()
    try:
        r=c.start(n,'--packets',1)
        before=file_hash(c.src)
        trace=[]
        broken=set()
        accepted=set()
        levels=[4200,1000,12200,819,6500,13000,15300]
        for step in range(300):
            if r['action']=='finished':
                break
            assert r['action'] in ('delegate','memory_hold'),r['action']
            d=r['decision']
            count=len(r.get('tasks',[]))
            trace.append(dict(action=r['action'],phase=r['phase'],done=r['done'],issued=count,
                     limit=d['limit'],available_mib=d['memory']['available_mib'],message=r['user_update']))
            assert count<=d['limit']<=20
            extra=[]
            if count:
                extra=['--returned',r['wave']]
                for f in h.assignments(r):
                    for cpt in f['checkpoints']:
                        Path(cpt['reply']).write_text(js(dict(batch=cpt['batch'],done=[[1,cpt['last']-cpt['first']+1]],issues=[])),encoding='utf-8')
                    view=h.read(f['request'])
                    for part in f['checkpoints']:
                        if r['phase'] not in broken:
                            broken.add(r['phase'])
                            if r['phase']=='audit':
                                Path(part['reply']).write_text('{"batch":',encoding='utf-8')
                            else:
                                Path(part['reply']).unlink()
                            continue
                        for unit,*keys in view['units'][part['first']-1:part['last']]:
                            key=r['phase'],unit
                            assert key not in accepted
                            accepted.add(key)
            r=c.step(levels[step%len(levels)],*extra)
        assert r['action']=='finished' and r['all_scheduled_reviewed'] and before==file_hash(c.src)
        perf=r['native']['performance']
        assert perf['failed_parts']=={'missing':1,'invalid':1} and len(accepted)==perf['accepted_units']
        pairs=sorted(json.loads(line)['keys'] for line in (c.run/'report/links.jsonl').read_text().splitlines())
        return dict(rows=n,simulated=True,source_unchanged=True,unique_accepted=len(accepted),
            coverage=r['coverage'],pair_hash=hashlib.sha256(js(pairs).encode()).hexdigest(),
            performance=perf,memory=r['native']['memory_summary'],trace=trace)
    finally:
        c.doCleanups()


if __name__=='__main__':
    print(json.dumps(exercise(int(sys.argv[1])),ensure_ascii=False,indent=2))
