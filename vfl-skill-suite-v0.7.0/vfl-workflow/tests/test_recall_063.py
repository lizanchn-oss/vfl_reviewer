from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from benchmark_recall_063 import PROFILE, build, experiment
import vfl_batch_store as store
import vfl_recall as rr
from vfl_packets import settings, byte_limit, candidate_units, compact_records
from vfl_data import connect, get, put, js, load_records, file_hash
from vfl_jobs import export_report

def point(i,text,branch=None,sheet='A'):
    return dict(text=text,role='testpoint',role_status='confirmed',parent_status='confirmed',
                raw_id='TP_'+str(i),parent_key=branch,source_refs=[dict(sheet=sheet,coordinate='G'+str(i))])

def points(*texts):
    return {str(i):point(i,t) for i,t in enumerate(texts,1)}

def ack(item):
    return dict(batch=item['id'],ok=[u[0] for u in item['view']['units']],issues=[])

class Retrieval(unittest.TestCase):
    def test_mixed(self):
        with TemporaryDirectory() as t:
            for kind in ('conflict','duplicate'):
                n=0
                for j in (0,4,9,12,15,19):
                    trial=experiment(Path(t)/'a.xlsx',40,j if kind=='conflict' else None,j if kind=='duplicate' else None)
                    n+=trial[kind]['base']
                    self.assertEqual(trial[kind]['now'],1)
                    self.assertLessEqual(trial['added_pct'],5)
                self.assertEqual(n,1)

    def test_cross_sheet_alias_and_scope(self):
        rec=points('当 MODE=2 时，读端口 响应码为 0xFF','if mode=2 then DMA_CH.response_code=0x01')
        rec['1']['source_refs'][0]['sheet']='B'
        aliases={'confirmed':{'DMA_CH':['读端口']}}
        self.assertFalse(rr.scan(rec,[],[],{'suspected':aliases['confirmed']})['proposals'])
        lead=rr.scan(rec,[],[],aliases)['proposals'][0]
        self.assertTrue(lead['cross_branch'])
        self.assertEqual(lead['route'],'conflict')
        rec['2']['role_status']='candidate'
        self.assertFalse(rr.scan(rec,[],[],aliases)['proposals'])

    def test_exclusive_mode_and_unknown(self):
        rec=points('if mode=2 then DMA_CH latency<=4 cycles','if mode=1 then DMA_CH 延迟至少 7 周期')
        self.assertFalse(rr.scan(rec,[],[])['proposals'])
        rec['2']['text']='DMA_CH 延迟至少 7 周期'
        lead=rr.scan(rec,[],[])['proposals'][0]
        self.assertTrue(lead['uncertain'])
        self.assertEqual(lead['route'],'uncertain')

    def test_version_and_ambiguity(self):
        rec=points('if mode=0 then REG_X reset_value=2','if mode=0 then REG_X 复位值为 2 旧版')
        lead=rr.scan(rec,[],[])['proposals'][0]
        self.assertEqual(lead['route'],'legacy')
        rec['1']['text']='当 mode=0 且 cfg=1 时，REG_X 复位值为 3'
        rec['2']['text']='if mode=0 then REG_X reset_value=2'
        self.assertEqual(rr.scan(rec,[],[])['proposals'][0]['route'],'uncertain')

    def test_gap_accounting(self):
        gaps=[dict(lane='D',reason='logic top_k',record_keys=['1','2','3']),
              dict(lane='C',reason='business top_k',record_keys=['2','1']),
              dict(lane='C',reason='posting_limit',record_keys=['1','2','3','4'])]
        rec=points('a','b','c','d')
        r=rr.scan(rec,[('P000001','1','2')],gaps)
        self.assertEqual(r['stats']['non_pair_events'],1)
        self.assertEqual(r['stats']['topk_unique'],2)
        self.assertEqual(r['stats']['topk_outside_base'],1)
        self.assertEqual(r['proposals'][0]['route'],'sample')
        self.assertEqual(r,rr.scan(rec,[('P000001','1','2')],gaps))

    def test_high_frequency_tail(self):
        rec={str(i):point(i,f'if mode={i} then DMA_X response_code=0') for i in range(300)}
        rec['299']['text']='当 mode=263 时，DMA_X 返回码为 1'
        lead=rr.scan(rec,[],[])['proposals'][0]
        self.assertEqual(set(lead['keys']),{'263','299'})

    def test_group_coverage_is_not_pair_coverage(self):
        rec=points(*(['DMA_TEST accept']*5))
        pairs={'P1':('1','2'),'P2':('2','3')}
        r=rr.scan(rec,[(u,*keys) for u,keys in pairs.items()],[])
        p=settings({})
        rr.allocate(rec,[],[(u,*keys) for u,keys in pairs.items()],p,r)
        for x in r['proposals']:
            if x['unit']:
                pairs[x['unit']]=x['keys']
        metrics=rr.coverage(r,rec,pairs,{'P1'},set(),dict(batches={'done':1},retrieval_limits=0),None,[])
        g=metrics['groups']['exact']
        self.assertEqual((g['reviewed'],g['reviewed_memberships'],g['reviewed_pairs'],g['possible_pairs']),(1,2,1,10))

    def test_full_budget_and_queue(self):
        rec={f'R{i:06d}':point(i,f'if mode={i//2} then DMA_CH latency={i%2}') for i in range(240)}
        for n in (0,19,20,39,40,80):
            edges=[(f'P{i+1:06d}',f'R{i:06d}',f'R{i+100:06d}') for i in range(n)]
            r=rr.scan(rec,edges,[])
            jobs,extra=rr.allocate(rec,[],edges,settings({'pair_items':1}),r)
            self.assertEqual(len(extra),n//20)
            self.assertEqual(len(jobs),n+n//20)
            self.assertEqual(r['stats']['unassigned_high_risk'],120-n//20)
            self.assertEqual([view['units'][0] for view,_ in jobs],edges+extra)
            self.assertEqual(len({(a,b) for _,a,b in edges+extra}),len(edges+extra))

    def test_oversize_does_not_starve_next(self):
        rec=points('A_X latency=1 '+'长'*4000,'A_X latency=2','B_X latency=1','B_X latency=2','f','g')
        p=settings({'input_bytes':4000})
        edges=[('P000001','5','6')]
        r=rr.scan(rec,edges,[])
        jobs,extra=rr.allocate(rec,[],edges,p,r)
        self.assertEqual(r['proposals'][0]['waiting'],'oversize')
        self.assertEqual(extra,[('P000002','3','4')])
        self.assertEqual(len(jobs),1)
        self.assertLessEqual(jobs[0][1],byte_limit(p))

    def test_report_split_evidence_and_integrity(self):
        with TemporaryDirectory() as t:
            src=Path(t)/'a.xlsx'
            run=Path(t)/'run'
            out=run/'report'
            build(src)
            sha=file_hash(src)
            self.assertTrue(store.prepare(run,src)['auto_core_layout_confirmed'])
            with closing(connect(run)) as db:
                store.plan(db,run,PROFILE)
                cfg=store.verify(db,run)
                rec=compact_records(load_records(db))
                old,_,_=candidate_units(rec,None)
                links=list(map(tuple,db.execute('SELECT id,a,b FROM links ORDER BY rowid')))
                self.assertEqual(links[:len(old)],old)
                detail=get(db,'recall_detail')
                target=next(row for row in detail['proposals'] if row['route']=='conflict')
                uid=target['unit']
                self.assertTrue(uid)
                batch=db.execute("select id from batches where payload like ?",('%'+uid+'%',)).fetchone()[0]
                store.split(db,cfg,batch)
                export_report(db,run,out)
                def summary():
                    return json.loads((out/'retrieval-coverage.json').read_text())
                self.assertEqual(summary()['reviewed_supplements'],0)
                self.assertEqual(summary()['splits'],1)
                while item:=store.job(db,cfg):
                    self.assertNotIn('PRIVATE_H',js(item['view']))
                    a=ack(item)
                    if uid in a['ok']:
                        a['ok'].remove(uid)
                        with self.assertRaises(ValueError):
                            store.submit(db,cfg,a)
                        a['issues']=[dict(unit=uid,type='conflict',status='suspected',reason='测试',refs=target['keys'][:1])]
                        with self.assertRaises(ValueError):
                            store.submit(db,cfg,a)
                        a['issues'][0]['refs']=target['keys']
                    store.submit(db,cfg,a)
                export_report(db,run,out)
                m=summary()
                self.assertEqual(m['routes']['conflict']['flagged'],1)
                self.assertEqual(m['reviewed_supplements'],m['added_pairs'])
                self.assertEqual(m['topk_reviewed']+m['topk_still_outside'],m['topk_unique'])
                self.assertEqual(len((out/'topk-unassigned.jsonl').read_text().splitlines()),m['topk_still_outside'])
                self.assertIn('renderRecall()',(out/'review.html').read_text())
                self.assertEqual(sha,file_hash(src))
                with db:
                    put(db,'recall_detail',{})
                with self.assertRaisesRegex(ValueError,'integrity'):
                    export_report(db,run,out)
