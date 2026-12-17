"""Measure the 0.6.2 synthetic port benchmark only. No real workbook data, no LLM calls."""
import sys,json,hashlib,itertools,collections
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from openpyxl import Workbook
wf=Path(sys.argv[1]).resolve()/'vfl-workflow'
sys.path.insert(0,str(wf/'scripts'))
from vfl_data import connect, load_records, js
from vfl_excel import BASE
import vfl_batch_store as store
from vfl_packets import compact_records, packs, request
C=collections.Counter
def run(root):
    src=root/'fixture.xlsx'
    w=Workbook()
    s=w.active
    s.title='vmm_planner'
    for row in BASE:
        s.append(row)
    s.append([None,'FL_MAIN','接口功能'])
    for i in range(4997):
        obj=f'port_{i//40:04d}'
        text=f'if cfg=0 then {obj} '+('accept' if i%2 else 'reject')+' transaction; 检查返回数据'
        s.append([None,None,None,'FL_'+obj if i%40==0 else None,obj if i%40==0 else None,'TP_'+str(i),text])
    w.save(src)
    r=root/'run'
    assert store.prepare(r,src)['auto_core_layout_confirmed']
    profile=json.loads((wf/'assets/glm-200k-16k.json').read_text())
    profile['model']='cli:opencode:internal/test'
    with closing(connect(r)) as db:
        plan=store.plan(db,r,profile)
        records=compact_records(load_records(db))
        edges={(a,b):json.loads(ps) for a,b,ps in db.execute('select a,b,lanes from links order by rowid')}
        gaps=[json.loads(x[0]) for x in db.execute('select data from gaps')]
        views=[json.loads(x[0]) for x in db.execute("select payload from batches order by rowid")]
    return profile,records,edges,gaps,views

def analyze(profile,rec,edges,gaps,views):
    planned=set(edges)
    h=hashlib.sha256()
    packets=collections.defaultdict(set)
    for i,v in enumerate(views):
        for u in v['units']:
            h.update(js(u).encode())
        for k,*_ in v['records']:
            packets[k].add(i)
    nums={k:int(r['raw_id'][3:]) for k,r in rec.items() if r['role']=='testpoint'}
    same_port=lambda a,b:nums[a]//40==nums[b]//40
    opposite=lambda a,b:nums[a]%2!=nums[b]%2
    groups=collections.defaultdict(list)
    for k,n in nums.items():
        groups[n//40].append(k)
    def stats(pairs):
        return dict(total=len(pairs),scheduled=len(pairs&planned),unassigned=len(pairs-planned),
                    unassigned_never_in_same_packet=sum(packets[a].isdisjoint(packets[b]) for a,b in pairs-planned))
    counts=C()
    top=collections.defaultdict(set)
    raw=C()
    oversize=[]
    for g in gaps:
        label=g['lane']+' '+g['reason']
        counts[label]+=1
        keys=g['record_keys']
        if 'top_k' in label:
            raw[g['lane']]+=len(keys)-1
            top[g['lane']].update(tuple(sorted((keys[0],k))) for k in keys[1:])
        else:
            oversize.append([g['lane'],g.get('label') or g.get('object'),len(keys),g.get('posting_count')])
    alltop=set().union(*top.values())
    port_pairs={p for keys in groups.values() for p in itertools.combinations(keys,2)}
    conflict={p for p in port_pairs if opposite(*p)}
    duplicate=port_pairs-conflict
    def group_stats(pairs,kind):
        def grp(a,b):return (nums[a]//40,nums[a]%2 if kind=='duplicate' else None)
        components={grp(*p) for p in pairs}
        included={grp(*p) for p in pairs&planned}
        touched={k for p in pairs&planned for k in p}
        never={k for p in pairs for k in p}-touched
        return dict(**stats(pairs),groups=len(components),groups_with_any_explicit_pair=len(included),
                    records_with_direct_comparison=len(touched),records_without_direct_comparison=len(never))
    print(js(dict(hash=h.hexdigest(),gaps=len(gaps),gap_records=counts,group_limits=oversize,
        explicit_by_paths=C('+'.join(v) for v in edges.values()),raw_top_k=raw,
        deferred_by_path={k:stats(v) for k,v in top.items()},all_deferred_top_k=stats(alltop),
        deferred_topk_same_port=stats(alltop & port_pairs),
        all_within_port=stats(port_pairs),duplicate=group_stats(duplicate,'duplicate'),conflict=group_stats(conflict,'conflict'),
        planned_cross_port=len(planned-port_pairs),deferred_cross_port=stats(alltop-port_pairs),
        planned_not_tp=sum(a not in nums or b not in nums for a,b in planned),
        missing_within_port_not_explicit_topk=len(port_pairs-planned-alltop),
        paths_in_conflicts=C('+'.join(edges[p]) for p in conflict&planned),
        sample_unassigned_opposites=[(rec[a]['raw_id'],rec[b]['raw_id']) for a,b in sorted(conflict-planned)[:4]]
    )))
if __name__=='__main__':
    with TemporaryDirectory() as d:
        analyze(*run(Path(d)))
