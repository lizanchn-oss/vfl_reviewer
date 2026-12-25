"""Replay artificial memory pressure against a 5,000-row baseline from benchmark_memory_066.py."""
from pathlib import Path
import json,sys,hashlib
from test_memory_066 import Queue,build,h
from vfl_data import js,file_hash
case=Queue('test_multi_wave')
case.setUp()
try:
    r=case.start(5000)
    before=file_hash(case.src)
    trace=[]
    seen=set()
    for step in range(200):
        if r['action']=='finished':
            break
        assert r['action'] in ('delegate','memory_hold'),r['action']
        n=len(r.get('tasks',[]))
        trace.append(dict(phase=r['phase'],action=r['action'],issued=n,limit=r['decision']['limit'],done=r['done'],
                          available_mib=r['decision']['memory']['available_mib']))
        assert n<=r['decision']['limit']
        if n:
            for spec in h.assignments(r):
                assert spec['batch'] not in seen
                seen.add(spec['batch'])
                h.simulate(spec,r['phase'])
        r=case.step([4000,1600,400,9000,9000,9000,9000,9000][step%8])
    assert r['action']=='finished' and r['all_scheduled_reviewed']
    assert len(seen)==r['batches']['done']+r['native']['sample_done']
    assert before==file_hash(case.src)
    old=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8').splitlines()[-1])['previous']
    pairs=sorted(json.loads(line)['keys'] for line in (case.run/'report/links.jsonl').read_text().splitlines())
    digest=hashlib.sha256(js(pairs).encode()).hexdigest()
    assert r['coverage']==old['coverage'] and digest==old['pair_hash']
    assert r['recall']['base_unit_sha256']==old['base_hash']
    print(json.dumps(dict(simulated=True,rows=5000,model_called=False,host='codeagent',unique_receipts=len(seen),
                     coverage=r['coverage'],source_unchanged=True,pair_hash=digest,summary=r['native'],trace=trace),indent=2))
finally:
    case.doCleanups()
